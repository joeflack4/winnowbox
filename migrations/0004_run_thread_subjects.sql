-- The Runs tab lists the emails a run ran on. Their subjects are kept on the run itself (header text only,
-- never a message body), so the list still reads well after the emails are archived or leave the inbox cache.
-- Same order as thread_ids; '' where the subject was not known. Older runs get an empty list.
alter table runs add column if not exists thread_subjects text[] not null default '{}';
