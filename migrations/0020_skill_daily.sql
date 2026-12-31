-- How many library skill runs asked the AI each day, everyone together (app/runner/model.py). The app's role can't
-- touch the table: it takes one through the function, inside its own transaction, so a refused run takes nothing.
-- Expand only.
create table skill_daily (
  day date primary key,
  runs integer not null default 0 check (runs >= 0)
);

create function skill_take_run(p_day date, p_cap integer) returns boolean
language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
begin
  insert into public.skill_daily (day) values (p_day) on conflict (day) do nothing;
  update public.skill_daily set runs = runs + 1 where day = p_day and runs < p_cap;
  return found;
end $$;

-- Gives back the run of a request that spent nothing (a bad token, the model not reached).
create function skill_return_run(p_day date) returns void
language sql security definer set search_path = pg_catalog, pg_temp as $$
  update public.skill_daily set runs = runs - 1 where day = p_day and runs > 0;
$$;

revoke all on function skill_return_run(date) from public;
grant execute on function skill_return_run(date) to winnowbox_app;
revoke all on function skill_take_run(date, integer) from public;
grant execute on function skill_take_run(date, integer) to winnowbox_app;
