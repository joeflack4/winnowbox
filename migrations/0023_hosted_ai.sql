-- Winnowbox's hosted AI (app/ai/hosted.py): who agreed to it, and what it costs per person and for everyone, in
-- whole millionths of a US dollar per UTC day. Expand only. (0024 is used by another change.)
--
-- The app's role can read its own person's figures and agreement, and can't write a figure: money is only moved by
-- the functions below, which run as the database owner.
create table ai_agreements (
  user_id uuid primary key default app_user_id() references users(id) on delete cascade,
  version text not null check (length(version) <= 200),  -- the text agreed to, and who runs the model
  agreed_at timestamptz not null
);

create table ai_spend (
  user_id uuid not null default app_user_id() references users(id) on delete cascade,
  day date not null,
  micro_usd bigint not null default 0 check (micro_usd >= 0),
  primary key (user_id, day)
);

-- A request that is under way: the most it can cost, already counted. Settling removes the row and corrects the
-- figures, once. One left over (the instance died) stays counted at the most.
create table ai_spend_holds (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default app_user_id() references users(id) on delete cascade,
  day date not null,
  micro_usd bigint not null check (micro_usd >= 0),
  shared boolean not null,  -- also counted in everyone's figure (not for the owner)
  expires_at timestamptz not null
);
create index ai_spend_holds_user on ai_spend_holds (user_id);

-- Everyone together, the owner not included. It names nobody, so it stays when an account is deleted.
create table ai_spend_everyone (
  day date primary key,
  micro_usd bigint not null default 0 check (micro_usd >= 0)
);

select protect_user_table('ai_agreements');
select protect_user_table('ai_spend');
select protect_user_table('ai_spend_holds');
revoke insert, update, delete on ai_spend, ai_spend_holds from winnowbox_app;

-- Counts p_amount (the most a request can cost) before it is made, in one step: the row of everyone's day is locked
-- first, so requests at the same moment are counted one after another and can't pass either limit together.
-- p_version: the text the person must have agreed to, with the hosted AI chosen; null is for the owner's own
-- deployment only. The owner has no limit and doesn't use up everyone's, and is counted all the same.
-- refused: 'off', 'person', 'everyone' or 'busy' (then nothing is counted).
create function hosted_reserve(
  p_day date, p_now timestamptz, p_amount bigint, p_cap bigint, p_cap_everyone bigint, p_version text, p_at_once integer
) returns table (hold uuid, refused text)
language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
declare
  me uuid := public.app_user_id();
  v_owner boolean;
  v_mine bigint;
  v_everyone bigint;
  v_hold uuid;
begin
  select u.is_owner into v_owner from public.users u where u.id = me and u.disabled_at is null;
  if v_owner is null or p_amount is null or p_amount < 0 or not (
    (p_version is null and v_owner) or (
      exists (select 1 from public.ai_choice c where c.user_id = me and c.mode = 'hosted')
      and exists (select 1 from public.ai_agreements a where a.user_id = me and a.version = p_version)
    )
  ) then
    return query select null::uuid, 'off'::text;
    return;
  end if;
  insert into public.ai_spend_everyone (day) values (p_day) on conflict (day) do nothing;
  select e.micro_usd into v_everyone from public.ai_spend_everyone e where e.day = p_day for update;
  insert into public.ai_spend (user_id, day) values (me, p_day) on conflict (user_id, day) do nothing;
  select s.micro_usd into v_mine from public.ai_spend s where s.user_id = me and s.day = p_day for update;
  -- Leftovers of requests that never finished: nobody knows what they cost, so their amount stays counted.
  delete from public.ai_spend_holds h where h.user_id = me and h.expires_at <= p_now;
  delete from public.ai_spend s where s.day < p_day - 90;  -- everybody's
  delete from public.ai_spend_holds h where h.day < p_day - 90;
  delete from public.ai_spend_everyone e where e.day < p_day - 90;
  if not v_owner then
    if v_mine + p_amount > p_cap then
      return query select null::uuid, 'person'::text;
      return;
    end if;
    if v_everyone + p_amount > p_cap_everyone then
      return query select null::uuid, 'everyone'::text;
      return;
    end if;
    if (select count(*) from public.ai_spend_holds h where h.user_id = me) >= p_at_once then
      return query select null::uuid, 'busy'::text;
      return;
    end if;
    update public.ai_spend_everyone e set micro_usd = e.micro_usd + p_amount where e.day = p_day;
  end if;
  update public.ai_spend s set micro_usd = s.micro_usd + p_amount where s.user_id = me and s.day = p_day;
  insert into public.ai_spend_holds (user_id, day, micro_usd, shared, expires_at)
    values (me, p_day, p_amount, not v_owner, p_now + interval '5 minutes') returning id into v_hold;
  return query select v_hold, null::text;
end $$;

-- Corrects a reservation to what the request did cost, on the day it was reserved. Works once per reservation, on
-- one's own only. Returns everyone's figure for that day, or null when the reservation is gone.
create function hosted_settle(p_hold uuid, p_actual bigint) returns bigint
language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
declare
  me uuid := public.app_user_id();
  v_day date;
  v_held public.ai_spend_holds;
  v_everyone bigint;
begin
  select h.day into v_day from public.ai_spend_holds h where h.id = p_hold and h.user_id = me;
  if v_day is null or p_actual is null or p_actual < 0 then
    return null;
  end if;
  select e.micro_usd into v_everyone from public.ai_spend_everyone e where e.day = v_day for update;
  delete from public.ai_spend_holds h where h.id = p_hold and h.user_id = me returning h.* into v_held;
  if v_held.id is null then
    return null;
  end if;
  update public.ai_spend s set micro_usd = greatest(0, s.micro_usd + p_actual - v_held.micro_usd)
    where s.user_id = me and s.day = v_day;
  if v_held.shared then
    update public.ai_spend_everyone e set micro_usd = greatest(0, e.micro_usd + p_actual - v_held.micro_usd)
      where e.day = v_day returning e.micro_usd into v_everyone;
  end if;
  return v_everyone;
end $$;

-- What is left of everyone's limit, for the page. Rounded down to a twentieth of the limit (below that, to a two
-- hundredth), so that watching it says little about what others do.
create function hosted_everyone_room(p_day date, p_cap bigint) returns bigint
language sql stable security definer set search_path = pg_catalog, pg_temp as $$
  select case
    when r.room >= p_cap / 20 then r.room / greatest(p_cap / 20, 1) * greatest(p_cap / 20, 1)
    else r.room / greatest(p_cap / 200, 1) * greatest(p_cap / 200, 1)
  end
  from (
    select greatest(0, p_cap - coalesce((select e.micro_usd from public.ai_spend_everyone e where e.day = p_day), 0))
      as room
  ) r;
$$;

revoke all on function hosted_reserve(date, timestamptz, bigint, bigint, bigint, text, integer) from public;
grant execute on function hosted_reserve(date, timestamptz, bigint, bigint, bigint, text, integer) to winnowbox_app;
revoke all on function hosted_settle(uuid, bigint) from public;
grant execute on function hosted_settle(uuid, bigint) to winnowbox_app;
revoke all on function hosted_everyone_room(date, bigint) from public;
grant execute on function hosted_everyone_room(date, bigint) to winnowbox_app;

alter table owner_alerts drop constraint owner_alerts_kind_check;
alter table owner_alerts add constraint owner_alerts_kind_check
  check (kind in ('daily_ai_limit', 'signup_jump', 'hosted_ai_half', 'hosted_ai_full'));
