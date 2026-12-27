-- How many questions everyone asked the help assistant each day (app/help/limits.py). It names nobody and holds no
-- question. Only the system connection uses it: the app role gets no grant. Expand only.
create table help_daily (
  day date primary key,
  questions integer not null
);
