-- Fresh Start marks an email that seems to give the sorting model orders: it is shown with a warning, asked about
-- apart from other senders' email, and never approved together with others.

alter table fresh_start_emails add column suspicious boolean not null default false;
