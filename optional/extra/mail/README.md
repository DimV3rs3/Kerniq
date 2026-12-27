# Mail 1.0.3

A mail plugin for Kerniq. This is not part of the core: copy the `mail` folder into your Kerniq `plugins/` directory or install it via the Plugins tab. No restart required. Requires Kerniq 0.1.9+: otherwise the form cannot send the password separately from the settings file and cannot update the mailbox list.

## Sign In

Open Settings, Plugins section, Mail. You can add multiple mailboxes, including several from the same provider.

- Gmail, iCloud, Yahoo, Yandex, and Mail.ru require an app password, not your regular password. IMAP must be enabled in the mail account. If the password is rejected, the provider's page for creating an app password is opened.
- For other providers, select Other and specify IMAP and SMTP servers.
- "Save mailbox" tests the login. The address stays in the "Saved mailboxes" list. This is a list, not editable. Deletion is selected from the same list.
- The password is not written to `plugins.json`. `state/mail_accounts.json` stores only `password_enc`. On Windows this uses DPAPI for the current account. If DPAPI is unavailable, the secret is encrypted with `state/.mail.key`. The password is never stored in plaintext. Old files with a `password` field are rewritten on next read.

## What the model can do

`mail_accounts`, `mail_folders`, `mail_status`, `mail_list`, `mail_read`, `mail_send`, `mail_forward`, `mail_download`, `mail_move`, `mail_delete`, `mail_mark`, `mail_search`.

Forward a message via `mail_forward`: the original is attached, you can add text above, the default subject is `Fwd:`. `mail_send` is not used for forwarding. Only the mailbox address goes in From, without a name from Kerniq.

`mail_read` returns everything by default: sender address, name, subject, body, attachments (name, type, size), time, and other headers. Any part can be disabled with `false`: `sender`, `name`, `subject`, `body`, `attachments`, `time`, `details`. HTML in the message body is decoded. Reading does not mark the message as read unless `mark_seen` is passed.

Attachments are saved to the Kerniq downloads folder. A message goes to trash by default, not deleted. Send, forward, and delete require confirmation.
