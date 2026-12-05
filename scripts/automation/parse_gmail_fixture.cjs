// Exercise n8n's real Gmail MIME adapter without Gmail, OAuth or a mailbox.
const fs = require('node:fs');
const path = require('node:path');
const root = path.dirname(path.dirname(process.env.AUTOMATION_TEST_N8N));
const {parseRawEmail} = require(path.join(root, 'n8n-nodes-base/dist/nodes/Google/Gmail/GenericFunctions.js'));
const context = {
  getNodeParameter: () => true,
  helpers: {prepareBinaryData: async (buffer, fileName, mimeType) => ({data: buffer.toString('base64'), fileName, mimeType})},
};
parseRawEmail.call(context, {id: 'synthetic-provider-001', raw: fs.readFileSync(0, 'utf8')}, 'attachment_')
  .then(item => process.stdout.write(JSON.stringify(item)))
  .catch(() => { process.stderr.write('Synthetic Gmail MIME parsing failed'); process.exitCode = 1; });
