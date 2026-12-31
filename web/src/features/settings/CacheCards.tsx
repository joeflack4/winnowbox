import { useId, useState, useEffect, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useSession, useSettings } from "@/api/hooks";
import { queryKeys } from "@/api/keys";
import { Button } from "@/components/ui/button";
import { usage, type Usage } from "@/cache/db";
import { eraseSavedMail } from "@/cache/device-cache";
import { CACHE_CHOICES, knowsDataSaver, updateCacheSettings, useCacheSettings, type Keep } from "@/cache/settings";
import { formatBytes } from "@/features/thread/MessageCard";
import { useUpdateSettings } from "./hooks";
import { Card } from "./parts";
import { Switch } from "./Switch";

const KEEP: { value: Keep; label: string; hint: string }[] = [
  { value: "headers", label: "Subjects and labels", hint: "Also senders and dates. The inbox shows at once when you open Winnowbox." },
  { value: "contents", label: "Subjects, labels and email text", hint: "Also the names of attachments, not the files. Emails open at once too." },
  { value: "nothing", label: "Nothing", hint: "Everything is loaded again each time." },
];

const minutes = (n: number) => (n === 1 ? "minute" : n < 60 ? `${n} minutes` : n === 60 ? "hour" : n === 1440 ? "day" : `${n / 60} hours`);

/** One labelled choice from a short list. */
function Choice({ label, hint, value, options, text, onChange }: {
  label: string;
  hint?: string;
  value: number;
  options: readonly number[];
  text: (value: number) => string;
  onChange: (value: number) => void;
}) {
  const id = useId();
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1.5">
      <div className="min-w-0 flex-1 basis-60">
        <label htmlFor={id} className="text-sm text-text">{label}</label>
        {hint ? <p id={`${id}-hint`} className="text-xs text-muted">{hint}</p> : null}
      </div>
      <select
        id={id}
        aria-describedby={hint ? `${id}-hint` : undefined}
        value={value}
        onChange={(event) => onChange(Number(event.target.value))}
        className="h-9 rounded-lg border border-border-strong bg-surface px-2 text-sm text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/40"
      >
        {options.map((option) => (
          <option key={option} value={option}>{text(option)}</option>
        ))}
      </select>
    </div>
  );
}

function Toggle({ label, hint, checked, disabled, onChange }: {
  label: string;
  hint?: string;
  checked: boolean;
  disabled?: boolean;
  onChange: (on: boolean) => void;
}) {
  const id = useId();
  return (
    <div className="flex items-center justify-between gap-4">
      <div className="min-w-0">
        <p id={id} className="text-sm text-text">{label}</p>
        {hint ? <p id={`${id}-hint`} className="text-xs text-muted">{hint}</p> : null}
      </div>
      <Switch checked={checked} disabled={disabled} onCheckedChange={onChange} labelledBy={id} describedBy={hint ? `${id}-hint` : undefined} />
    </div>
  );
}

function Radios<T extends string>({ legend, value, options, onChange }: {
  legend: string;
  value: T;
  options: readonly { value: T; label: string; hint: string }[];
  onChange: (value: T) => void;
}) {
  const name = useId();
  return (
    <fieldset className="space-y-2">
      <legend className="sr-only">{legend}</legend>
      {options.map((option) => (
        <label key={option.value} className="flex cursor-pointer items-start gap-3 rounded-xl border border-border px-3 py-2.5 has-checked:border-accent has-checked:bg-accent/5">
          <input
            type="radio"
            name={name}
            checked={value === option.value}
            onChange={() => onChange(option.value)}
            aria-describedby={`${name}-${option.value}`}
            aria-label={option.label}
            className="mt-1 accent-accent"
          />
          <span>
            <span className="block text-sm text-text">{option.label}</span>
            <span id={`${name}-${option.value}`} className="block text-xs text-muted">{option.hint}</span>
          </span>
        </label>
      ))}
    </fieldset>
  );
}

const Indented = ({ children }: { children: ReactNode }) => <div className="space-y-4 border-l-2 border-border pl-4">{children}</div>;

function SavedNow() {
  const client = useQueryClient();
  const user = useSession().data?.user.email;
  const { keep, maxMb } = useCacheSettings();
  const [found, setFound] = useState<Usage | null>(null);
  const [erased, setErased] = useState(false);
  useEffect(() => {
    if (!user) return;
    let current = true;
    const look = () => void usage(user).then((next) => current && setFound(next));
    look();
    const timer = setInterval(look, 2000); // saving goes on in the background
    return () => {
      current = false;
      clearInterval(timer);
    };
  }, [user, keep, maxMb]);

  const erase = async () => {
    await eraseSavedMail();
    void client.invalidateQueries({ queryKey: queryKeys.session }); // saving goes on once this is answered
    setFound({ bytes: 0, threads: 0 });
    setErased(true);
  };
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border pt-4">
      <p role="status" className="text-sm text-muted">
        {found === null || found.bytes === 0
          ? erased ? "Erased. Mail is saved again as you use the app." : "Nothing is saved here right now."
          : `${formatBytes(found.bytes)} saved here${found.threads > 0 ? `, with the text of ${found.threads} ${found.threads === 1 ? "email" : "emails"}` : ""}.`}
      </p>
      <Button size="sm" onClick={() => void erase()} disabled={!found?.bytes}>
        Erase saved mail
      </Button>
    </div>
  );
}

/** The one choice here that is the account's and not the device's. */
function ServerCopy({ keeps }: { keeps: boolean | undefined }) {
  const update = useUpdateSettings();
  return (
    <div className="border-t border-border pt-4">
      <Toggle
        label="Also keep subjects and labels in Winnowbox's database"
        hint="For all your devices: one that has nothing saved then opens faster. Never the text. Off, the server forgets your inbox soon after you stop using it."
        checked={keeps ?? false}
        disabled={keeps === undefined || update.isPending}
        onChange={(on) => void update.mutateAsync({ keep_mail_on_server: on }).catch(() => undefined)}
      />
    </div>
  );
}

/** What is kept of the mail: in this browser (a device choice) and, for the owner, on the server. */
export function SavedMailCard() {
  const settings = useCacheSettings();
  const account = useSettings();
  const owner = useSession().data?.user.is_owner ?? false;
  return (
      <Card
        id="saved-mail-heading"
        title="Mail saved on this device"
        intro="Saved mail makes Winnowbox faster. It stays in this browser, and signing out erases it. On a shared computer, choose Nothing."
      >
        <div className="space-y-4">
          <Radios legend="What to save on this device" value={settings.keep} options={KEEP} onChange={(keep) => updateCacheSettings({ keep })} />
          {settings.keep === "contents" ? (
            <Indented>
              <Choice
                label="Space to use, at most"
                hint="When it is full, the emails you haven't opened for longest are erased first."
                value={settings.maxMb}
                options={CACHE_CHOICES.maxMb}
                text={(mb) => `${mb} MB`}
                onChange={(maxMb) => updateCacheSettings({ maxMb })}
              />
              <Choice
                label="Save ahead"
                hint="After each sync, the newest emails are saved before you open them."
                value={settings.ahead}
                options={CACHE_CHOICES.ahead}
                text={(n) => (n === 0 ? "Only emails I open" : `Newest ${n} emails`)}
                onChange={(ahead) => updateCacheSettings({ ahead })}
              />
              <Choice
                label="When I open a saved email, check Gmail again"
                hint="The saved copy shows meanwhile. An email with a newer message is always checked."
                value={settings.recheckMinutes}
                options={CACHE_CHOICES.recheckMinutes}
                text={(n) => (n === 0 ? "Every time" : `If saved over ${n === 60 ? "an " : n === 1440 ? "a " : ""}${minutes(n)} ago`)}
                onChange={(recheckMinutes) => updateCacheSettings({ recheckMinutes })}
              />
            </Indented>
          ) : null}
          {owner ? <ServerCopy keeps={account.data?.keep_mail_on_server} /> : null}
          <SavedNow />
        </div>
      </Card>
  );
}

/** When this browser syncs. Device choices, never sent to the server. */
export function SyncCard() {
  const settings = useCacheSettings();
  const auto = settings.sync === "auto";
  return (
      <Card id="sync-heading" title="Sync with Gmail" intro="When this browser asks Gmail for news. The Sync button always works.">
        <div className="space-y-4">
          <Radios
            legend="How to sync"
            value={settings.sync}
            options={[
              { value: "auto", label: "Automatic", hint: "Syncs by itself at the moments you choose below." },
              { value: "manual", label: "Manual", hint: "Syncs only when you press Sync, apart from the very first time and the check at the end of this card." },
            ]}
            onChange={(sync) => updateCacheSettings({ sync })}
          />
          {auto ? (
            <Indented>
              <Toggle label="When I open Winnowbox" checked={settings.onOpen} onChange={(onOpen) => updateCacheSettings({ onOpen })} />
              <Toggle label="When I come back to its tab" checked={settings.onReturn} onChange={(onReturn) => updateCacheSettings({ onReturn })} />
              <Choice
                label="While it is open"
                hint="Only while you can see the page."
                value={settings.everyMinutes}
                options={CACHE_CHOICES.everyMinutes}
                text={(n) => (n === 0 ? "Never" : `Every ${minutes(n)}`)}
                onChange={(everyMinutes) => updateCacheSettings({ everyMinutes })}
              />
              {knowsDataSaver() ? (
                <Toggle
                  label="Pause while Data Saver is on"
                  hint="Follows your device's own setting."
                  checked={settings.pauseOnDataSaver}
                  onChange={(pauseOnDataSaver) => updateCacheSettings({ pauseOnDataSaver })}
                />
              ) : null}
            </Indented>
          ) : null}
          <div className="border-t border-border pt-4">
            <Choice
              label="Before I change or answer an email, sync first"
              hint="If a new message arrived in it, nothing is changed and you are told. This also works with manual sync."
              value={settings.checkBeforeMinutes}
              options={CACHE_CHOICES.checkBeforeMinutes}
              text={(n) => (n === 0 ? "Never" : `If the last sync is over ${n === 60 ? "an " : ""}${minutes(n)} old`)}
              onChange={(checkBeforeMinutes) => updateCacheSettings({ checkBeforeMinutes })}
            />
          </div>
        </div>
      </Card>
  );
}
