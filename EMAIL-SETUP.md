# Email setup — step by step

Sender: **naevaspam@gmail.com**
Recipient: **sangeet05@yahoo.com**

You need four things from Google before anything else. Do them in this order.

---

## Step 1 — Turn on 2-Step Verification

App passwords do not exist until 2FA is on.

1. Go to https://myaccount.google.com/security
2. Find **2-Step Verification**
3. If it says "Off", click it and follow the prompts (phone number + code)

## Step 2 — Create the App Password

1. Go to https://myaccount.google.com/apppasswords
   (or: Google Account → search "App passwords")
2. Name it something like `job agent`
3. Click **Create**
4. Google shows **16 characters in 4 groups**, like:

   ```
   abcd efgh ijkl mnop
   ```

5. Copy it. **Spaces are fine** — the agent strips them.

> If you see "The setting you are looking for is not available", 2FA is not on
> yet. Go back to Step 1.

> **Your normal Gmail password will not work.** Gmail rejects it with
> `535 5.7.8 Username and Password not accepted`. That is Google's design, not
> a bug in the agent.

## Step 3 — Put the password in `config.local.json`

In `C:\Users\NAEHA\Mom-job-hunt`, create a file named exactly
**`config.local.json`**:

```json
{
  "smtp_password": "abcdefghijklmnop",
  "email_password": "abcdefghijklmnop"
}
```

- Put your 16 characters in, spaces optional.
- Both keys hold the *same* value. `smtp_password` is for sending,
  `email_password` is for reading her replies.
- **This file must never be committed.** It is already gitignored. Verify with:

  ```powershell
  py settings.py
  ```

  You want to see:
  ```
  config.local.json gitignored: yes
  ```

## Step 4 — Point `config.json` at your address

Open `config.json`, find `"email_digest"`, and set these four lines.
Leave `"password": ""` alone — never put a password in this file, it is public.

```json
"email_digest": {
  "enabled": true,
  "frequency": "daily",
  "username": "naevaspam@gmail.com",
  "to": "sangeet05@yahoo.com",
  "reply_to": "naevaspam@gmail.com",
  "smtp_host": "smtp.gmail.com",
  "smtp_port": 587,
  "imap_host": "imap.gmail.com",
  "imap_port": 993
}
```

**`reply_to` is the important one.** Her one-tap "I applied" clicks come back to
this address, so it must be the same Gmail account whose inbox the agent reads.

---

## Step 5 — Test it

```powershell
py tools/test_email.py
```

Should print:

```
  enabled    True
  username   naevaspam@gmail.com
  to         sangeet05@yahoo.com
  reply_to   naevaspam@gmail.com
  password   set (16 chars)
```

Then send yourself one:

```powershell
py tools/test_email.py --send
```

If that works, send the full sample digest with three fake jobs:

```powershell
py tools/test_email.py --sample
```

Open it on your phone. That is what she will see.

---

## Step 6 — Test the one-tap loop

In the sample email:

1. Tap **I applied** on the first job
2. Your mail app opens a reply — subject is already `APPLIED 101`
3. Just press **Send**
4. Back in the terminal:

```powershell
py tools/inbox.py            # shows what would change
py tools/inbox.py --apply    # actually changes it
```

You want:

```
  -> #101 Core Banking Program Manager  packet_ready -> applied
```

(On the real run the ids will be real track ids, not 101.)

---

## When something goes wrong

| Error | Cause | Fix |
|---|---|---|
| `535 5.7.8 Username and Password not accepted` | Using the normal Gmail password, or 2FA is off | Step 1 and Step 2 |
| `SMTPAuthenticationError` with a link | Google blocked the sign-in | That link lets you allow it; or regenerate the app password |
| `Connection unexpectedly closed` | Firewall blocking port 587 | Set `"smtp_port": 465` — the agent switches to SSL automatically |
| `no password: put "smtp_password" in config.local.json` | File missing or named wrong | Must be `config.local.json` in the repo root |
| `[inbox] cannot connect` | IMAP not enabled for the account | Gmail Settings → Forwarding and POP/IMAP → Enable IMAP |
| Email lands in spam | Normal for a brand-new sender | Mark "not spam" once; later ones arrive properly |

---

## What happens in normal use

Once configured, you never run any of this by hand:

```
py job_agent.py
  -> fetches, scores, writes packets, checks them for invented facts
  -> emails her the digest if there is anything new
  -> reads her one-tap replies and updates the tracker itself
```

That last line means the tracker finally records what she applied to, without
either of you opening a terminal.

---

## One thing to decide

`reply_to` is `naevaspam@gmail.com` — your address, not hers. So her taps come
to *you*. That is fine, and it means the IMAP password sits in your own account.
If you would rather they came to her directly, set `reply_to` to her Yahoo
address, but then you cannot read them over IMAP without her Yahoo password.

Keeping it on your Gmail is the safer choice.
