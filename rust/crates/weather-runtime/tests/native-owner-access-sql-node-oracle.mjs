// emit the original statement for one mature canonical request
import {
  canonicalBytes,
  maturedAccessRequest,
  sha256,
} from "../../../../deploy/test/fixtures/adjustment-owner-requests.mjs";
import {
  buildAdjustmentConfirmationAccessBurnSqlV3,
} from "../../../../deploy/scripts/adjustment-evaluation-package.mjs";

const request = maturedAccessRequest();
const digest = sha256(request);
process.stdout.write(canonicalBytes(request));
process.stdout.write(`${digest}\n`);
process.stdout.write(buildAdjustmentConfirmationAccessBurnSqlV3(request, digest));
