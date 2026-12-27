"""The help assistant: a robot that answers questions about using Winnowbox from Winnowbox's own documentation.

The work is done by a separate, private help service that is called over HTTP. This package holds everything that
talks to it, and **imports nothing from the rest of the app**, so no mail, address, label or account detail can reach
it by accident (``tests/help/test_isolation.py`` checks that). What goes out: the documentation in this repository,
the question a person typed (or a customer's message the owner pasted), ratings and decisions about drafts, and a
made-up id for the person that the routes work out (``app/api/help.py``).
"""
