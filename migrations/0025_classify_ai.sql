-- The owner's switch: run Classify on the AI they chose instead of the Claude routine (app/api/classify_ai.py).
-- Expand only, and off for every row. (0023 and 0024 belong to other changes.) The table already has its grants and
-- row-level security (0022).
alter table ai_choice add column classify boolean not null default false;
