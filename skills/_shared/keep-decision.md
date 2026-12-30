# Keep an approved decision

Shared step of `kindle` and `weigh-development-paths`: a person has just approved a spec or picked a way, and is asked one time whether that decision goes into the vault. Without a clear yes nothing is written, and the skill goes on as it would without this step.

1. **Ask only when all of this is true.** Otherwise don't mention it and go on:
   - A person approved it in this conversation, in their own words. With `--auto`, in a headless run, or where another skill called this one, there is no question.
   - The detection ladder (`claudron-engine.md` §1) says `present-with-vault`. Use the verdict you have from the look for earlier notes; run it now if you have none.
   - No point of it is still open, the person did not call it private, and it is not already in the vault or on its way there.
   - You have not asked about it yet: once per decision in a session, whatever the answer was. A changed text that is shown again is the same question, not a second one.
2. **Show the note, then ask.** A title of at most 80 characters and a text of at most 1,000 characters, in this form:

   ```markdown
   Title: Webhook retries on a fixed schedule
   ## Decision
   A failed webhook is sent again after 1, 5 and 30 minutes, then set aside for a person.
   ## Rationale
   Receivers can plan for a fixed schedule, and the queue stays short.
   ## Alternatives
   - Growing pauses: the last try would come a day later, too late for the receiver.
   - Endless tries: one dead receiver would hold up the queue for all.

   Comes from: plan "Webhook retries"
   ```

   It holds the decision, its reason, and each way that was turned down with its reason in one line. Nothing else from the conversation: no names of people, no secrets, no quotes. Before you ask, put the line of where the note comes from at the end of the text, or before `## Supersedes` where the text has that section, each time after an empty line, as `../capture/SKILL.md` gives it in its Step 3 ("Where the note comes from") and under its rules, so the person sees it and approves it with the text. Then ask:

   > Keep this decision in the vault? Everyone with access to the vault can read it, and the next plan on this topic can find it. (yes/no)

   When the decision replaces an earlier note, the question itself says it, before "(yes/no)": `It replaces the note "TITLE" of DATE.` Only then does the text you show end with `## Supersedes` and `[[TITLE]]`. Without that sentence nothing is named as replaced. The earlier note itself stays unchanged.
3. **Only a clear yes writes.** It has to come from the person, after the question, and for the text as it was shown. After "yes, but" with a change, show the changed text and ask again. With anything else write nothing and go on.
4. **`/claudna:capture` writes it**, nothing else does: `/claudna:capture --type decision` with the title, the text word for word, and `--project` with the repository's name when the decision is about this repository. No summary, no links and no tags added. When it answers that a note already covers this, nothing is written yet: put its question to the person, and add to a note or create a second one only on their word.
5. **An error?** Say the reason in one line, leave the note's text in the conversation, don't try again, and go on.
