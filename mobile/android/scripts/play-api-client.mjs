#!/usr/bin/env node

import { createSign } from "node:crypto";

export const packageName = "farm.ballydidean.weather";
// bind the watch lane to the exact identifier returned by this app's play catalog
export const wearInternalTrack = "wear:internal";

const oauthAudience = "https://oauth2.googleapis.com/token";
const publisherOrigin = "https://androidpublisher.googleapis.com";
const publisherPath = `/androidpublisher/v3/applications/${packageName}`;
const uploadPath = `/upload/androidpublisher/v3/applications/${packageName}`;
const oauthTimeoutMillis = 10_000;
const requestTimeoutMillis = 60_000;
const mediaTimeoutMillis = 180_000;
const safeIdentifier = /^[A-Za-z0-9_.:-]{1,160}$/u;

// expose only bounded publisher diagnostics without response messages or bodies
export class PlayApiError extends Error {
  // retain numeric and allowlisted google fields for operator decisions
  constructor(status, stage, fields = {}) {
    const suffix = [fields.googleStatus, fields.reason, fields.domain, fields.method]
      .filter(Boolean)
      .join(" ");
    super(`${stage} failed${status ? ` with HTTP ${status}` : ""}${suffix ? ` (${suffix})` : ""}`);
    this.name = "PlayApiError";
    this.status = status;
    this.stage = stage;
    this.googleStatus = fields.googleStatus;
    this.reason = fields.reason;
    this.domain = fields.domain;
    this.method = fields.method;
  }
}

// encode one jwt member without padded or non-url-safe base64
function base64Url(value) {
  return Buffer.from(value).toString("base64url");
}

// retain one allowlisted diagnostic identifier
function boundedIdentifier(value) {
  return typeof value === "string" && safeIdentifier.test(value) ? value : undefined;
}

// classify known commit-mode rejections without retaining arbitrary google messages
function commitMessageReason(message) {
  // disclose only fixed diagnostic codes for recognized public parameter errors
  if (typeof message === "string" && /changesNotSentForReview.*must not be set/iu.test(message)) {
    return "REVIEW_DEFERRAL_NOT_ALLOWED";
  }
  // retain an actionable active-review boundary without exposing the response text
  if (typeof message === "string" && /changes (?:are )?already in review/iu.test(message)) {
    return "CHANGES_ALREADY_IN_REVIEW";
  }
  return undefined;
}

// extract only documented non-secret google error classifications
function safeGoogleFields(document) {
  const error = document && typeof document === "object" ? document.error : undefined;
  const legacy = Array.isArray(error?.errors) ? error.errors : [];
  const details = Array.isArray(error?.details) ? error.details : [];
  const info = details.find((detail) => detail && typeof detail === "object" &&
    typeof detail["@type"] === "string" && detail["@type"].endsWith("ErrorInfo"));
  return {
    googleStatus: boundedIdentifier(error?.status),
    reason: boundedIdentifier(info?.reason) ?? boundedIdentifier(legacy[0]?.reason) ?? commitMessageReason(error?.message),
    domain: boundedIdentifier(info?.domain) ?? boundedIdentifier(legacy[0]?.domain),
    method: boundedIdentifier(info?.metadata?.method)
  };
}

// parse an error response without exposing its message or raw payload
async function responseError(response, stage) {
  let document;
  try {
    document = await response.json();
  } catch {
    document = undefined;
  }
  return new PlayApiError(response.status, stage, safeGoogleFields(document));
}

// reject paths that could escape or reinterpret the fixed publisher root
function checkedPath(path) {
  // require one bounded relative path without a fragment
  if (typeof path !== "string" || path.length < 1 || path.length > 1_024 ||
    path.startsWith("/") || path.includes("#") || /[\\\u0000-\u0020\u007f]/u.test(path)) {
    throw new PlayApiError(0, "Play request configuration", { reason: "INVALID_PATH" });
  }
  const [route, query = ""] = path.split("?", 2);
  const segments = route.split("/");
  // validate every encoded segment before url construction
  for (const segment of segments) {
    let decoded;
    try {
      decoded = decodeURIComponent(segment);
    } catch {
      throw new PlayApiError(0, "Play request configuration", { reason: "INVALID_PATH" });
    }
    // reject empty, traversal and encoded separator segments
    if (!decoded || decoded === "." || decoded === ".." || decoded.includes("/") || decoded.includes("\\") ||
      decoded.includes("%") || /[\u0000-\u0020\u007f]/u.test(decoded)) {
      throw new PlayApiError(0, "Play request configuration", { reason: "INVALID_PATH" });
    }
  }
  const parameters = new URLSearchParams(query);
  // reserve uploadtype for the media endpoint selected by the client
  if (parameters.has("uploadType")) {
    throw new PlayApiError(0, "Play request configuration", { reason: "INVALID_PATH" });
  }
  return path;
}

// validate the private account shape without echoing any field value
function checkedAccount(account) {
  // require only the service-account fields used by oauth
  if (!account || account.type !== "service_account" ||
    typeof account.client_email !== "string" || account.client_email.length < 1 ||
    typeof account.private_key !== "string" || account.private_key.length < 1) {
    throw new PlayApiError(0, "Play client configuration", { reason: "INVALID_SERVICE_ACCOUNT" });
  }
  return account;
}

// sign one short-lived android publisher assertion
function serviceAssertion(account, nowSeconds) {
  const header = base64Url(JSON.stringify({ alg: "RS256", typ: "JWT" }));
  const claims = base64Url(JSON.stringify({
    aud: oauthAudience,
    exp: nowSeconds + 600,
    iat: nowSeconds,
    iss: account.client_email,
    scope: "https://www.googleapis.com/auth/androidpublisher"
  }));
  const unsigned = `${header}.${claims}`;
  try {
    const signer = createSign("RSA-SHA256");
    signer.update(unsigned);
    signer.end();
    return `${unsigned}.${signer.sign(account.private_key, "base64url")}`;
  } catch {
    throw new PlayApiError(0, "Play client configuration", { reason: "INVALID_PRIVATE_KEY" });
  }
}

// exchange the private assertion for one bounded oauth token
async function accessToken(account, fetchImpl) {
  const assertion = serviceAssertion(account, Math.floor(Date.now() / 1_000));
  const requestBody = new URLSearchParams({
    assertion,
    grant_type: "urn:ietf:params:oauth:grant-type:jwt-bearer"
  });
  let response;
  try {
    response = await fetchImpl(oauthAudience, {
      body: requestBody,
      headers: { "content-type": "application/x-www-form-urlencoded" },
      method: "POST",
      signal: AbortSignal.timeout(oauthTimeoutMillis)
    });
  } catch {
    throw new PlayApiError(0, "Play OAuth exchange", { reason: "NETWORK_ERROR" });
  }
  // convert oauth rejection into bounded diagnostics
  if (!response.ok) {
    throw await responseError(response, "Play OAuth exchange");
  }
  let document;
  try {
    document = await response.json();
  } catch {
    throw new PlayApiError(response.status, "Play OAuth exchange", { reason: "MALFORMED_RESPONSE" });
  }
  // reject malformed success responses before publisher access
  if (typeof document?.access_token !== "string" || document.access_token.length < 1) {
    throw new PlayApiError(response.status, "Play OAuth exchange", { reason: "MALFORMED_RESPONSE" });
  }
  return document.access_token;
}

// build one fixed-origin publisher client with a short-lived credential
export async function createPlayClient(account, { fetchImpl = globalThis.fetch } = {}) {
  const checked = checkedAccount(account);
  // require an injectable or platform fetch implementation
  if (typeof fetchImpl !== "function") {
    throw new PlayApiError(0, "Play client configuration", { reason: "INVALID_FETCH" });
  }
  const token = await accessToken(checked, fetchImpl);

  // send one authenticated request beneath the fixed application root
  async function request(path, {
    method = "GET",
    body,
    media,
    contentType = "application/octet-stream",
    allowNotFound = false
  } = {}) {
    const safePath = checkedPath(path);
    const normalizedMethod = typeof method === "string" ? method.toUpperCase() : "";
    // retain only methods used by the publisher edit protocol
    if (!["GET", "POST", "PUT", "DELETE"].includes(normalizedMethod)) {
      throw new PlayApiError(0, "Play request configuration", { reason: "INVALID_METHOD" });
    }
    const hasBody = body !== undefined;
    const hasMedia = media !== undefined;
    // keep json and media boundaries unambiguous
    if ((hasBody && hasMedia) || ((normalizedMethod === "GET" || normalizedMethod === "DELETE") && (hasBody || hasMedia))) {
      throw new PlayApiError(0, "Play request configuration", { reason: "INVALID_BODY" });
    }
    // allow only byte-oriented media payloads
    if (hasMedia && !Buffer.isBuffer(media) && !(media instanceof Uint8Array)) {
      throw new PlayApiError(0, "Play request configuration", { reason: "INVALID_MEDIA" });
    }
    // keep caller-selected media types free of header control characters
    if (hasMedia && (typeof contentType !== "string" || !/^[a-z0-9][a-z0-9.+-]*\/[a-z0-9][a-z0-9.+-]*$/iu.test(contentType))) {
      throw new PlayApiError(0, "Play request configuration", { reason: "INVALID_MEDIA" });
    }
    // require json request bodies to be plain records
    const bodyPrototype = hasBody && body && typeof body === "object"
      ? Object.getPrototypeOf(body)
      : undefined;
    if (hasBody && (!body || typeof body !== "object" || Array.isArray(body) ||
      (bodyPrototype !== Object.prototype && bodyPrototype !== null))) {
      throw new PlayApiError(0, "Play request configuration", { reason: "INVALID_BODY" });
    }
    let serializedBody;
    try {
      serializedBody = hasBody ? JSON.stringify(body) : undefined;
    } catch {
      throw new PlayApiError(0, "Play request configuration", { reason: "INVALID_BODY" });
    }
    const querySeparator = safePath.includes("?") ? "&" : "?";
    const url = hasMedia
      ? `${publisherOrigin}${uploadPath}/${safePath}${querySeparator}uploadType=media`
      : `${publisherOrigin}${publisherPath}/${safePath}`;
    const headers = {
      accept: "application/json",
      authorization: `Bearer ${token}`
    };
    // select the exact request content type for its payload
    if (hasMedia) {
      headers["content-type"] = contentType;
    } else if (hasBody) {
      headers["content-type"] = "application/json";
    }
    let response;
    try {
      response = await fetchImpl(url, {
        body: hasMedia ? media : serializedBody,
        headers,
        method: normalizedMethod,
        signal: AbortSignal.timeout(hasMedia ? mediaTimeoutMillis : requestTimeoutMillis)
      });
    } catch {
      throw new PlayApiError(0, "Play API request", { reason: "NETWORK_ERROR" });
    }
    // let callers distinguish one expected missing resource
    if (response.status === 404 && allowNotFound) {
      return null;
    }
    // expose only bounded response classifications on failure
    if (!response.ok) {
      throw await responseError(response, "Play API request");
    }
    // accept empty successful delete and commit responses
    if (response.status === 204) {
      return null;
    }
    try {
      return await response.json();
    } catch {
      throw new PlayApiError(response.status, "Play API request", { reason: "MALFORMED_RESPONSE" });
    }
  }

  return { request };
}
