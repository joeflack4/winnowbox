-- How many questions were asked of the help assistant each day, by each account (under the made-up id the help
-- service knows it by) and by everyone together (app/help/limits.py). No question is here. Only the system connection
-- uses it: the app role gets no grant. Expand only.
create table help_daily (
  day date not null,
  who text not null,
  questions integer not null,
  primary key (day, who)
);
