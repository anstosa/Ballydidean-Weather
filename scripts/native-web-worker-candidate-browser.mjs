import assert from "node:assert/strict";
import { chromium } from "playwright";

const BROWSER_DEADLINE_MS = 10_000;
const UI_DEADLINE_MS = 5_000;
const ADMIN_SETTINGS_PATH = "/api/v1/admin/sites/ballydidean/forecast-adjustment-settings";
const FORECAST_PATH = "/api/v1/sites/ballydidean/forecast";

// exercise the public forecast switch and actual future chart selection
async function requirePublicForecastBrowser(page, origin, forecastClock, label) {
  // align only the browser presentation clock with the complete deterministic fixture
  await page.clock.setFixedTime(new Date(forecastClock));
  // observe the real one-day forecast read before navigation
  const forecastRead = page.waitForResponse((response) =>
    new URL(response.url()).pathname === FORECAST_PATH && response.request().method() === "GET",
  );
  await page.goto(`${origin}/forecast`, {
    waitUntil: "domcontentloaded",
    timeout: BROWSER_DEADLINE_MS,
  });
  const response = await forecastRead;
  assert.equal(response.status(), 200, label);
  const forecast = await response.json();
  assert.equal(forecast.data.length, 24, label);
  assert.deepEqual(forecast.adjustmentSettings, {
    version: 1, temperature: true, wind: true, rain: true,
  });
  await page.locator('[data-forecast-charts][data-forecast-days="1"]').waitFor();
  // retain the original complete one-day chart population
  const charts = await page.locator("[data-forecast-chart]").evaluateAll((nodes) =>
    nodes.map((node) => node.getAttribute("data-forecast-chart")),
  );
  assert.deepEqual(charts, [
    "temperature", "wind", "rain-rate", "clouds", "humidity",
    "air-quality", "uv-index", "pressure", "tide",
  ]);
  const range = page.getByRole("group", { name: "Forecast range" });
  assert.equal(await range.getByRole("button", { name: "Today" }).getAttribute("aria-pressed"), "true");
  const toggle = page.getByRole("switch", { name: "Adjusted", exact: true });
  await toggle.waitFor();
  assert.equal(await toggle.getAttribute("aria-checked"), "true", label);
  assert.equal(await toggle.isEnabled(), true, label);
  const scrubber = page.getByRole("slider", { name: "Forecast time scrubber" });
  await scrubber.waitFor();
  const currentPosition = Number(await scrubber.getAttribute("data-forecast-current-position"));
  const futureIndex = Math.ceil(currentPosition);
  const finalHour = Number(await scrubber.getAttribute("aria-valuemax")) - 1;
  assert.ok(Number.isFinite(currentPosition) && futureIndex <= finalHour, label);
  await scrubber.press("Home");
  // select the first real hour beyond the graph's current time
  for (let index = 0; index < futureIndex; index += 1) {
    await scrubber.press("ArrowRight");
  }
  assert.equal(Number(await scrubber.getAttribute("aria-valuenow")), futureIndex, label);
  const wind = page.locator('[data-forecast-chart="wind"] [data-forecast-value="0"]');
  const adjusted = (await wind.textContent())?.trim();
  assert.ok(adjusted, label);
  await toggle.click();
  assert.equal(await toggle.getAttribute("aria-checked"), "false", label);
  assert.equal(Number(await scrubber.getAttribute("aria-valuenow")), futureIndex, label);
  assert.notEqual((await wind.textContent())?.trim(), adjusted, `${label}: raw wind chart`);
  await toggle.click();
  assert.equal(await toggle.getAttribute("aria-checked"), "true", label);
  assert.equal((await wind.textContent())?.trim(), adjusted, label);
  // retain responsive layout while the actual forecast charts are rendered
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true, label);
}

// exercise real administrator form navigation and rendered controls
export async function requireNativeAdminBrowser(origin, password, forecastClock) {
  const browser = await chromium.launch({
    executablePath: chromium.executablePath(),
    headless: true,
    timeout: BROWSER_DEADLINE_MS,
    args: ["--disable-background-networking"],
  });
  try {
    // inspect the established desktop and phone viewports without changing settings
    for (const [label, viewport] of [
      ["desktop", { width: 1100, height: 850 }],
      ["mobile", { width: 390, height: 844 }],
    ]) {
      const context = await browser.newContext({
        viewport, timezoneId: "America/Los_Angeles", serviceWorkers: "block",
      });
      try {
        let unexpectedOrigins = 0;
        const settingsMethods = [];
        // keep every browser request inside the fixture and record any unintended attempt
        await context.route("**/*", (route) => {
          const request = route.request();
          const url = new URL(request.url());
          // refuse attempted external network without retaining URLs in diagnostics
          if (url.origin !== origin) {
            unexpectedOrigins += 1;
            return route.abort();
          }
          // allow only ordinary administrator settings reads in this rendered workflow
          if (url.pathname === ADMIN_SETTINGS_PATH) {
            const method = request.method();
            settingsMethods.push(method);
            // never submit a settings mutation even if the UI unexpectedly requests it
            if (method !== "GET") {
              return route.abort();
            }
          }
          return route.continue();
        });
        const page = await context.newPage();
        page.setDefaultTimeout(UI_DEADLINE_MS);
        const errors = [];
        // retain only the count of browser script failures
        page.on("pageerror", () => errors.push("pageerror"));
        await page.goto(`${origin}/admin`, {
          waitUntil: "domcontentloaded",
          timeout: BROWSER_DEADLINE_MS,
        });
        await page.getByRole("heading", { name: "Admin sign in" }).waitFor();
        await page.getByLabel("Password").fill(password);
        // observe the real protected settings read before submitting the sign-in form
        const settingsRead = page.waitForResponse((response) =>
          new URL(response.url()).pathname === ADMIN_SETTINGS_PATH &&
          response.request().method() === "GET",
        );
        await page.getByRole("button", { name: "Sign in" }).click();
        const settingsResponse = await settingsRead;
        assert.equal(settingsResponse.status(), 200, label);
        assert.deepEqual(await settingsResponse.json(), {
          data: { version: 1, temperature: true, wind: true, rain: true },
        });
        await page.getByRole("heading", { name: "Property sensors" }).waitFor();
        await page.getByRole("heading", { name: "Forecast adjustments" }).waitFor();
        const form = page.locator("[data-admin-forecast-adjustments]");
        await form.waitFor();
        // wait for the completed asynchronous settings render rather than the initial shell
        await page.waitForFunction(() =>
          document.querySelectorAll("[data-admin-forecast-adjustments] input:checked:not(:disabled)").length === 3,
        );
        assert.equal(await form.getByRole("checkbox").count(), 3, label);
        // verify the real post-bootstrap read without submitting any settings write
        for (const name of ["Temperature", "Wind", "Rain"]) {
          assert.equal(await form.getByRole("checkbox", { name }).isChecked(), true, `${label}: ${name}`);
        }
        // retain the established no-horizontal-overflow view contract
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true, label);
        await page.getByRole("button", { name: "Log out" }).click();
        await page.getByRole("heading", { name: "Admin sign in" }).waitFor();
        await requirePublicForecastBrowser(page, origin, forecastClock, label);
        assert.equal(errors.length, 0, `${label}: browser page errors`);
        assert.equal(unexpectedOrigins, 0, `${label}: unexpected external-origin attempts`);
        assert.ok(settingsMethods.length > 0 && settingsMethods.every((method) => method === "GET"),
          `${label}: administrator settings traffic was not read-only`);
      } finally {
        await context.close();
      }
    }
  } finally {
    await browser.close();
  }
}
