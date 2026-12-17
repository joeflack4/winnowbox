import {
  Archive,
  AtSign,
  Bell,
  Binary,
  Bookmark,
  Bot,
  Brain,
  BrainCircuit,
  Briefcase,
  Building2,
  CalendarCheck,
  Check,
  CheckCheck,
  ClipboardCheck,
  ClipboardList,
  Clock,
  Copy,
  CreditCard,
  Download,
  ExternalLink,
  Eye,
  File,
  FileSearch,
  FileText,
  Filter,
  Flag,
  Flame,
  Folder,
  Forward,
  Globe,
  Heart,
  Home,
  Inbox,
  Layers,
  Lightbulb,
  Link,
  ListChecks,
  ListOrdered,
  ListTree,
  Lock,
  Mail,
  MailOpen,
  MessageSquare,
  NotebookPen,
  Package,
  Paperclip,
  Pencil,
  Pin,
  Plane,
  Receipt,
  RefreshCw,
  Reply,
  Rocket,
  Search,
  Send,
  Share2,
  ShieldCheck,
  ShoppingCart,
  Sparkles,
  Star,
  Tag,
  Tags,
  Target,
  Trash2,
  Trophy,
  Upload,
  User,
  Users,
  Wallet,
  WandSparkles,
  Workflow,
  Wrench,
  Zap,
  type LucideIcon,
} from "lucide-react";

/**
 * Action icons. The server stores an action's icon as a lucide name in kebab case ("trash-2").
 * Only the icons listed here are bundled, so the picker and the rows always agree.
 */
export const ACTION_ICONS = {
  archive: Archive,
  "at-sign": AtSign,
  bell: Bell,
  binary: Binary,
  bookmark: Bookmark,
  bot: Bot,
  brain: Brain,
  "brain-circuit": BrainCircuit,
  briefcase: Briefcase,
  "building-2": Building2,
  "calendar-check": CalendarCheck,
  check: Check,
  "check-check": CheckCheck,
  "clipboard-check": ClipboardCheck,
  "clipboard-list": ClipboardList,
  clock: Clock,
  copy: Copy,
  "credit-card": CreditCard,
  download: Download,
  "external-link": ExternalLink,
  eye: Eye,
  file: File,
  "file-search": FileSearch,
  "file-text": FileText,
  filter: Filter,
  flag: Flag,
  flame: Flame,
  folder: Folder,
  forward: Forward,
  globe: Globe,
  heart: Heart,
  home: Home,
  inbox: Inbox,
  layers: Layers,
  lightbulb: Lightbulb,
  link: Link,
  "list-checks": ListChecks,
  "list-ordered": ListOrdered,
  "list-tree": ListTree,
  lock: Lock,
  mail: Mail,
  "mail-open": MailOpen,
  "message-square": MessageSquare,
  "notebook-pen": NotebookPen,
  package: Package,
  paperclip: Paperclip,
  pencil: Pencil,
  pin: Pin,
  plane: Plane,
  receipt: Receipt,
  "refresh-cw": RefreshCw,
  reply: Reply,
  rocket: Rocket,
  search: Search,
  send: Send,
  "share-2": Share2,
  "shield-check": ShieldCheck,
  "shopping-cart": ShoppingCart,
  sparkles: Sparkles,
  star: Star,
  tag: Tag,
  tags: Tags,
  target: Target,
  "trash-2": Trash2,
  trophy: Trophy,
  upload: Upload,
  user: User,
  users: Users,
  wallet: Wallet,
  "wand-sparkles": WandSparkles,
  workflow: Workflow,
  wrench: Wrench,
  zap: Zap,
} as const satisfies Record<string, LucideIcon>;

export type ActionIconName = keyof typeof ACTION_ICONS;

/** Used when an action names an icon this build does not bundle. */
export const FALLBACK_ACTION_ICON: ActionIconName = "sparkles";

/** The component for an icon name from the server. Unknown names get the fallback icon. */
export function getActionIcon(name: string | null | undefined): LucideIcon {
  if (name && Object.hasOwn(ACTION_ICONS, name)) return ACTION_ICONS[name as ActionIconName];
  return ACTION_ICONS[FALLBACK_ACTION_ICON];
}

function titleCase(name: string): string {
  return name
    .split("-")
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(" ");
}

/**
 * The picker list for the action form (WP8): every bundled icon with a readable name, sorted by
 * name. About 70 entries; `name` is the value to save in `Action.icon`.
 */
export const ICON_CHOICES: readonly { name: ActionIconName; label: string; icon: LucideIcon }[] = (
  Object.keys(ACTION_ICONS) as ActionIconName[]
)
  .sort()
  .map((name) => ({ name, label: titleCase(name), icon: ACTION_ICONS[name] }));

/**
 * Icons for the seeded actions, by seed key (`Action.key`). The rows use the icon the server
 * stores, and fall back to this when the stored name is unknown.
 */
export const SEEDED_ACTION_ICONS: Readonly<Record<string, ActionIconName>> = {
  "confirm-classification": "check-check",
  classify: "brain-circuit",
  "classify-emails": "brain-circuit",
  "apply-to-jobs": "briefcase",
  "classify-all": "brain-circuit",
  archive: "archive",
  trash: "trash-2",
  "list-job-postings": "list-ordered",
  "organize-hierarchy": "list-tree",
  reply: "reply",
  forward: "forward",
  "update-workflowy": "refresh-cw",
  "propose-workflowy-update": "lightbulb",
};

/** The icon for an action: its stored icon if bundled, else the seed icon for its key, else the fallback. */
export function iconForAction(action: { icon: string; key: string | null }): LucideIcon {
  if (Object.hasOwn(ACTION_ICONS, action.icon)) return ACTION_ICONS[action.icon as ActionIconName];
  const seeded = action.key ? SEEDED_ACTION_ICONS[action.key] : undefined;
  return getActionIcon(seeded);
}
