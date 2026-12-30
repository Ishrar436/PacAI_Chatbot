# Putting Pac AI online

This guide uses Render (render.com), because it can keep the student database
on a disk and runs in Singapore, close to Bangladesh.

**Cost when checked on 30 December 2026:** about $7 a month for the server and
$0.25 a month for a 1 GB disk, plus what Gemini charges. Check the prices
again before you pay. Do not use a free server: it deletes the student
database when it restarts.

## 1. Before you start

- [ ] **Use a paid Gemini key.** Turn on billing for the key's project in
      Google AI Studio and set a monthly budget alert. On the free plan,
      Google can use the chats to improve its products, people may read them,
      and its terms say not to send personal information. Students share
      names, phone numbers and results, so the free plan is only for testing.
- [ ] **Choose a counsellor password** with 12 or more characters. Do not use
      it anywhere else.
- [ ] **Add a privacy page** to your website. Say what is saved, who can see
      it, that Google Gemini processes the chat, and how to ask for deletion.
      Also say that counsellors may call or message the student, and that the
      browser remembers the last chat for 30 days.
- [ ] **Ask a counsellor to check** the rules, fees and bank estimates.
- [ ] Run the tests in the project folder. Both must pass:

```powershell
.venv\Scripts\python.exe -m Tests
```

```powershell
.venv\Scripts\python.exe -m Tests live
```

## 2. Put the code on GitHub

The code is in the `PacAI_Chatbot` repository. To send new changes, run these
one by one in the project folder:

```powershell
git add .
```

```powershell
git commit -m "What changed"
```

```powershell
git push
```

The repository should be **private**, because the Data folder and the rules
belong to the agency: on GitHub, open **Settings > General > Danger Zone >
Change visibility**.

Never upload `.env`. (`.gitignore` stops this.) If a key is ever visible on
GitHub, make a new one at once.

## 3. Start it on Render

1. Make a Render account and connect your GitHub.
2. Choose **New > Blueprint** and pick the repository. Render reads
   `render.yaml`.
3. Fill in the values it asks for:

| Name | What to write |
|---|---|
| `GEMINI_API_KEY` | Your paid key |
| `GEMINI_MODEL` | The same value as in your `.env` |
| `COUNSELLOR_PASSWORD` | Your new password, 12 or more characters |
| `ALLOWED_SITES` | Your website, such as `https://www.example.com` |

4. Wait until it says it is live. If something is missing, the log says
   "Pac AI cannot go live" and explains what to fix.

## 4. Check it

- [ ] Open the Render address on your phone and chat with made-up details.
- [ ] Open `/counsellor`. The name is `counsellor`. Find the made-up student,
      then delete them.
- [ ] Open `/counsellor/my-ip`. It must show the same address as
      whatismyip.com. Try it on mobile data and on Wi-Fi: the two should be
      different. **If it does not match, do not share the chat yet.** All
      students would share one message limit.

## 5. Add it to your website

Add this before `</body>`, with your own Render address:

```html
<script src="https://YOUR-CHAT-ADDRESS/widget.js" defer></script>
```

A green "Ask Pac AI" button appears in the corner. In WordPress, a "header and
footer code" plugin can add it. If your website works both with and without
`www`, write both addresses in `ALLOWED_SITES`, with a comma between them.

Start small: share it with 10 to 20 students and read every chat for a week.

## Good to know

**Limits:** 10 messages a minute in one chat, 100 in ten minutes and 500 a day
from one internet connection, and 2,000 a day in total. Change the total with
`MAX_MESSAGES_PER_DAY`, and the others in `App/protection.py`. The counts start
again when the server restarts.

**Calling students:** the counsellor page opens on "Call today". After a call,
set the status and a reminder, then press Save. The rules for the list are in
`App/followups.py`. The AI only suggests a message; a counsellor checks and
sends it.

**Backups:** a copy is made every day and kept for 7 days, on the same disk.
Render also keeps its own daily disk copies for 7 days. Once a week, use
**Export** on the counsellor page and keep that file somewhere safe and
private.

**Deleting a student** removes them from the database and our daily copies.
Render's disk copies keep them for up to 7 more days, and Excel files you
exported must be cleaned by hand.

**Updating:** change the code, run both tests, then `git add .`,
`git commit -m "What changed"` and `git push`. Render runs the first test
again and only updates if it passes. The chat stops for a few seconds.
