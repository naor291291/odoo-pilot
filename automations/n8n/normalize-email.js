// Shared by the Gmail workflow and the synthetic MIME acceptance test.
const result = [];
for (const [i, item] of $input.all().entries()) {
  const mail = item.json;
  const eventId = mail.id; // Gmail immutable message ID, scoped by the configured source/mailbox.
  if (!eventId || typeof eventId !== 'string') throw new Error('Missing stable provider message ID');
  const attachments = [];
  let total = 0;
  for (const [key, file] of Object.entries(item.binary || {})) {
    // Ignore inline signatures/images; PDF is the only supported MVP business attachment.
    if (!(file.fileName || '').toLowerCase().endsWith('.pdf')) continue;
    const buffer = await this.helpers.getBinaryDataBuffer(i, key);
    total += buffer.length;
    if (total > 8 * 1024 * 1024 || attachments.length >= 3) throw new Error('PDF attachment limit exceeded');
    attachments.push({name: file.fileName, data: buffer.toString('base64')});
  }
  result.push({json: {
    event_id: eventId,
    subject: String(mail.subject || '').slice(0, 300),
    sender: String(mail.from?.value?.[0]?.address || '').slice(0, 320),
    text: String(mail.text || '').slice(0, 40000),
    attachments,
  }, pairedItem: {item: i}});
}
return result;
