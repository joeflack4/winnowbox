# Winnowbox: open questions

None of these block the build. Each has the default the build uses. Answer any of them and the lead will change it.

Section numbers (§) refer to [IMPLEMENTATION_GUIDE.md](IMPLEMENTATION_GUIDE.md).

## Behaviour

**Q1. Should "Apply to jobs" also show in an unconfirmed `?job...` section?**
Default: no. In `?job-hunt` the first button is Confirm classification, and Apply to jobs appears once the label is confirmed to `job-hunt`. "List job postings" shows in both. (§10.5)

**Q2. The forced first button takes one of the 5 places. Is that right?**
The spec says the first 5 actions in your order are always the buttons, and also that Classify, Confirm and Apply are always first in their sections. Default: the forced action is button 1, then your first 4. Your fifth moves into the menu in those sections only. (§10.5)

**Q3. Are Archive, Delete, Reply and Forward part of the same ordered list as skill actions?**
Default: yes, so you can reorder them. Seeded order: Archive, Delete, List job postings, Organize hierarchy, Reply, Forward. (§10.2)

**Q4. Should rows show priority labels?**
Priority labels are not groups, so they would otherwise be invisible. Default: small chips after the subject. (§9.2)

**Q5. Which actions should be locked?**
Default: locked are Confirm classification, Classify, Classify all, Apply to jobs, Organize hierarchy, Archive, Delete, Reply, Forward. Editable are List job postings and the two WorkFlowy drafts. Locked actions can still be reordered. (§10.2)

**Q6. Should draft actions show on rows as disabled buttons?**
Default: no. Drafts show only on the Actions page until published. (§9.7)

**Q7. May the classifier suggest a label that doesn't exist yet?**
Default: no. It picks from your existing labels. A switch on the Classification page allows new ones. (§9.8)

**Q8. The "done" rule: who checks it?**
Default: the app checks it itself before calling Claude. It archives only when the last message was sent by you and is exactly `done` (any capitalisation). `done.` and `all done` don't count. A switch turns it off. (§10.3)

**Q22. Do you also write "done" from a different email address?**
Default: only messages sent from the connected mailbox itself count as yours. A "done" sent from another address of yours is classified like any other email, because a sender address can be faked. If you do this often, we can add your other address with a signature check. (§10.3)

**Q9. Organize hierarchy: which message is organized?**
Default: the whole thread's text goes to the skill. The reply goes only to your own address. (§10.4)

**Q10. Apply to jobs on several emails at once?**
Default: no, one email per run. (§9.4)

**Q11. Should the label tools include rename and delete?**
The spec lists create, add and apply. Default: rename and delete are included, in Settings, and delete asks first because Gmail removes the label from every email. (§9.5)

**Q12. How many inbox threads should load?**
Default: the newest 300. (§5.4)

## Claude

**Q13. The app can't write a skill to your Claude account. Is the workaround acceptable?**
No API does this; your account skills change only through a card you accept. Default: the app sends the current rules with every classify run, so changes work at once. The page also shows when the account skill is out of date and can email you the new text to accept. (§4.7)

**Q14. Which model should the routine use?**
Each run starts a cloud session, which uses part of your plan even for a small job. Default suggestion: Sonnet 5.5. It is your choice when you create the routine. (§4.2)

**Q15. How should results come back from Claude?**
Default: the session posts its result to the app, and the app makes the Gmail change (safer). If that turns out not to work from a cloud session, the fallback is that the session changes Gmail itself through your Gmail connector. The lead tests both once. (§4.4)

**Q16. Would you pay a small API bill for faster classification later?**
A routine run takes a minute or more. Calling the API directly would take seconds, but needs a Console account with prepaid credits and a second copy of each skill. Default: not in v1. (§4.3, §19)

**Q17. The job pipeline says it runs on your PC. Should the app's "Apply to jobs" start it from the cloud?**
Default: yes, the app starts the `apply-to-jobs-in-email` skill in a cloud session and that skill decides how to reach the PC. If that can't work, the local runner on a computer you choose is the fallback. (§4.3)

## Data and hosting

**Q18. Is it acceptable to keep email subjects and sender names in the database?**
They are cached so the page loads quickly and stays inside Gmail's limits. Bodies are never stored. Default: yes. The alternative is slower loads after each idle period. (§5.7, §12)

**Q19. A new Neon project, or share the existing one?**
Default: a new project, so the two apps share nothing. (§7.1)

**Q20. Is the name Winnowbox acceptable?**
No trademark database was searched, and `winnowbox.com` is registered by someone else (it serves no site). Default: keep the name; the app uses the Cloud Run address. (§8)

**Q21. Session length?**
Default: you stay signed in for 14 days per browser. (§11.1)
