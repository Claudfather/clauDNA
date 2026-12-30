# Did it work: one line in the plan

Shared text of `forge`, `kindle` and `development-retro`: a plan or spec says in one line how one will see whether it worked. Later `/claudna:development-retro <plan>` sets that line against what happened.

**The line** says what a person or a number will show once the work is in use, where one looks, and by when. It is a paragraph of its own, with an empty line before it. When nothing would show it from outside, it says that, with the reason:

```markdown
Worked if: at most 1 webhook in 100 fails · Look: `reports/webhooks.csv`, last row · By: 4 weeks after the last merge
Worked if: a new colleague sets the tool up without asking · Look: ask the next one who starts · By: 2031-03-31
Worked if: can't be seen from outside, only names in the code change
```

- **It comes from the plan itself:** the observable result the plan already names, or the line of the spec it builds on, taken over as it stands. When the plan names none, write what a person can see or do afterwards, without a number; that something still runs counts too, such as the page that still opens after a move to a new server. `can't be seen` is only for work that changes nothing anyone who uses it could notice. Don't ask for it separately; whoever reads the plan can change it there.
- **Make up no number and no place.** A place is one that exists, or one that the plan builds; with none to name, say whom to ask. What a person can see counts without a number.
- **By** is a date, or a span that counts from the merge of the plan's last part. You propose it, long enough for the result to show.
- **A plan without the line stays as it is.** No check asks for it, and nobody adds it to an older plan unasked.

**Where others can read it, the place stands by its kind only.** In an issue, a pull request or a repository's docs the line says "our error page" and gives no address, no account, no name of a person or customer and no figure from a place that others can't see, unless the person wants it there. The target in the line itself stays, and a file of that same repository may be named. This holds for every such line: one you just wrote, one that came with the spec, one in a document that is exported there, and the retro's answer. Change the copy that goes out, not the document that is kept.
