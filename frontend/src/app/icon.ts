import {
  LucideArrowLeftRight, LucideArrowRight, LucideBookOpen, LucideBriefcaseBusiness,
  LucideBusFront, LucideCalendarDays, LucideCheck, LucideInbox, LucideTarget, LucideChartColumn, LucideChartNoAxesCombined, LucideChevronDown, LucideChevronLeft, LucideChevronRight, LucideChevronsLeft, LucideChevronsRight, LucideCoffee,
  LucideCopy, LucideCreditCard, LucideFileText, LucideFlag, LucideHandCoins, LucideHouse, LucideLayers2, LucideListFilter, LucideLockKeyhole, LucideMenu, LucideMove, LucidePaperclip, LucidePencil,
  LucidePiggyBank, LucidePlus, LucideSearch, LucideSettings, LucideShoppingCart, LucideSplit, LucideTramFront,
  LucideTrash2, LucideTrendingUp, LucideUsersRound, LucideUtensils, LucideWallet, LucideX, LucideZap,
  provideLucideConfig, provideLucideIcons,
} from '@lucide/angular';

export { LucideDynamicIcon as Icon } from '@lucide/angular';

const icons = {
  'arrow-right': LucideArrowRight,
  'arrow-left-right': LucideArrowLeftRight,
  'book-open': LucideBookOpen,
  'briefcase-business': LucideBriefcaseBusiness,
  'bus-front': LucideBusFront,
  'chevron-down': LucideChevronDown,
  'chevron-left': LucideChevronLeft,
  'chevron-right': LucideChevronRight,
  check: LucideCheck,
  'collapse-sidebar': LucideChevronsLeft,
  'expand-sidebar': LucideChevronsRight,
  coffee: LucideCoffee,
  copy: LucideCopy,
  filter: LucideListFilter,
  'credit-card': LucideCreditCard,
  'cash-flow': LucideChartNoAxesCombined,
  reports: LucideChartColumn,
  calendar: LucideCalendarDays,
  review: LucideInbox,
  goal: LucideTarget,
  'hand-coins': LucideHandCoins,
  accounts: LucideLayers2,
  house: LucideHouse,
  'lock-keyhole': LucideLockKeyhole,
  menu: LucideMenu,
  'piggy-bank': LucidePiggyBank,
  plus: LucidePlus,
  search: LucideSearch,
  settings: LucideSettings,
  'shopping-cart': LucideShoppingCart,
  'tram-front': LucideTramFront,
  'trending-up': LucideTrendingUp,
  sharing: LucideUsersRound,
  utensils: LucideUtensils,
  wallet: LucideWallet,
  x: LucideX,
  zap: LucideZap,
  edit: LucidePencil,
  move: LucideMove,
  delete: LucideTrash2,
  flag: LucideFlag,
  split: LucideSplit,
  paperclip: LucidePaperclip,
  'file-text': LucideFileText,
};

export type IconName = keyof typeof icons;

export const iconProviders = [
  provideLucideConfig({ size: 21, strokeWidth: 1.5, nonScalingStroke: true }),
  provideLucideIcons(...Object.entries(icons).map(([name, { icon }]) => ({ name, node: icon.node }))),
];
