import {
  Armchair, ArrowDownLeft, ArrowLeftRight, ArrowRightLeft, ArrowUpRight,
  Baby, BadgeDollarSign, Banknote, BanknoteArrowDown, Blocks, BookOpen,
  BriefcaseBusiness, Building, Building2, BusFront, Car, CarFront, CircleDollarSign, CircleHelp,
  Coffee, CookingPot, CreditCard, Cross, Droplets, Dumbbell, Ellipsis, FileCheck,
  Folder, Fuel, Gavel, Gift, Globe, GraduationCap, Hammer, HandCoins,
  HandHeart, HeartHandshake, HeartPulse, Hospital, Hotel, House, KeyRound, Landmark,
  Luggage, Megaphone, Monitor, Package, Paperclip, PartyPopper, PawPrint,
  Percent, PiggyBank, Pill, Plane, PlaneTakeoff, Plug, ReceiptText, Repeat2, Scale,
  ScrollText, Shapes, Shield, ShieldCheck, Shirt, ShoppingBag, Smile,
  ShoppingBasket, ShoppingCart, SlidersHorizontal, Smartphone, Sparkles,
  SquareParking, Stethoscope, Tag, Tickets, Trash2, TrendingUp,
  Truck, UsersRound, Utensils, Wallet, Wifi, Wrench, Zap,
  type LucideIconData,
} from '@lucide/icons';
import { normalizeMatch, type Category } from './finance';

export type CategoryAppearance = Pick<Category, 'name' | 'kind' | 'group' | 'icon'>;

interface CategoryIconDefinition {
  key: string;
  label: string;
  icon: LucideIconData;
  defaults?: readonly string[];
  groups?: readonly string[];
}

const definitions: readonly CategoryIconDefinition[] = [
  {key: 'circle-dollar-sign', label: 'Dollar sign', icon: CircleDollarSign, groups: ['Income']},
  {key: 'banknote', label: 'Banknote', icon: Banknote, defaults: ['Paychecks', 'Salary']},
  {key: 'percent', label: 'Percent', icon: Percent, defaults: ['Interest']},
  {key: 'badge-dollar-sign', label: 'Dollar badge', icon: BadgeDollarSign, defaults: ['Business Income']},
  {key: 'hand-coins', label: 'Hand with coins', icon: HandCoins, defaults: ['Other Income']},
  {key: 'trending-up', label: 'Growth chart', icon: TrendingUp, defaults: ['Investments', 'Dividends & Capital Gains']},
  {key: 'heart-handshake', label: 'Heart handshake', icon: HeartHandshake, groups: ['Gifts & Donations']},
  {key: 'hand-heart', label: 'Hand with heart', icon: HandHeart, defaults: ['Charity', 'Donations']},
  {key: 'gift', label: 'Gift', icon: Gift, defaults: ['Gifts']},
  {key: 'car-front', label: 'Car', icon: CarFront, groups: ['Auto & Transport']},
  {key: 'car', label: 'Rental car', icon: Car, defaults: ['Car Rentals']},
  {key: 'bus-front', label: 'Bus', icon: BusFront, defaults: ['Public Transit']},
  {key: 'fuel', label: 'Fuel pump', icon: Fuel, defaults: ['Gas', 'Fuel']},
  {key: 'wrench', label: 'Wrench', icon: Wrench, defaults: ['Auto Maintenance']},
  {key: 'square-parking', label: 'Parking sign', icon: SquareParking, defaults: ['Parking & Tolls']},
  {key: 'arrow-right-left', label: 'Turnaround arrows', icon: ArrowRightLeft, defaults: ['Taxi & Ride Shares']},
  {key: 'house', label: 'House', icon: House, groups: ['Housing']},
  {key: 'landmark', label: 'Bank', icon: Landmark, groups: ['Financial']},
  {key: 'building', label: 'Building', icon: Building, defaults: ['Mortgage']},
  {key: 'key-round', label: 'Key', icon: KeyRound, defaults: ['Rent']},
  {key: 'hammer', label: 'Hammer', icon: Hammer, defaults: ['Home Improvement']},
  {key: 'plug', label: 'Plug', icon: Plug, groups: ['Bills & Utilities']},
  {key: 'trash-2', label: 'Trash can', icon: Trash2, defaults: ['Garbage']},
  {key: 'droplets', label: 'Water drops', icon: Droplets, defaults: ['Water']},
  {key: 'zap', label: 'Lightning', icon: Zap, defaults: ['Gas & Electric']},
  {key: 'wifi', label: 'Wi-Fi', icon: Wifi, defaults: ['Internet & Cable']},
  {key: 'smartphone', label: 'Phone', icon: Smartphone, defaults: ['Phone']},
  {key: 'cooking-pot', label: 'Cooking pot', icon: CookingPot, groups: ['Food & Dining']},
  {key: 'shopping-basket', label: 'Basket', icon: ShoppingBasket, defaults: ['Groceries']},
  {key: 'utensils', label: 'Fork and knife', icon: Utensils, defaults: ['Restaurants & Bars']},
  {key: 'coffee', label: 'Coffee cup', icon: Coffee, defaults: ['Coffee Shops']},
  {key: 'luggage', label: 'Suitcase', icon: Luggage, groups: ['Travel', 'Travel & Lifestyle']},
  {key: 'tickets', label: 'Tickets', icon: Tickets, defaults: ['Entertainment & Recreation']},
  {key: 'sparkles', label: 'Sparkles', icon: Sparkles, defaults: ['Personal']},
  {key: 'paw-print', label: 'Paw print', icon: PawPrint, defaults: ['Pets']},
  {key: 'party-popper', label: 'Party popper', icon: PartyPopper, defaults: ['Fun Money']},
  {key: 'plane', label: 'Airplane', icon: Plane, defaults: ['Flights']},
  {key: 'hotel', label: 'Hotel', icon: Hotel, defaults: ['Hotels']},
  {key: 'globe', label: 'Globe', icon: Globe, defaults: ['Other Travel', 'Business Utilities & Communication']},
  {key: 'shopping-bag', label: 'Shopping bag', icon: ShoppingBag, groups: ['Shopping']},
  {key: 'shopping-cart', label: 'Shopping cart', icon: ShoppingCart, defaults: ['Shopping', 'General Shopping']},
  {key: 'shirt', label: 'Shirt', icon: Shirt, defaults: ['Clothing']},
  {key: 'armchair', label: 'Armchair', icon: Armchair, defaults: ['Furniture & Housewares']},
  {key: 'monitor', label: 'Monitor', icon: Monitor, defaults: ['Electronics']},
  {key: 'baby', label: 'Baby', icon: Baby, groups: ['Children'], defaults: ['Child Care']},
  {key: 'blocks', label: 'Toy blocks', icon: Blocks, defaults: ['Child Activities']},
  {key: 'graduation-cap', label: 'Graduation cap', icon: GraduationCap, groups: ['Education'], defaults: ['Student Loans']},
  {key: 'book-open', label: 'Open book', icon: BookOpen, defaults: ['Education']},
  {key: 'heart-pulse', label: 'Heart pulse', icon: HeartPulse, groups: ['Health & Wellness']},
  {key: 'stethoscope', label: 'Stethoscope', icon: Stethoscope, defaults: ['Medical Visits']},
  {key: 'hospital', label: 'Hospital', icon: Hospital, defaults: ['Medical']},
  {key: 'pill', label: 'Pill', icon: Pill, defaults: ['Pharmacy']},
  {key: 'cross', label: 'Medical cross', icon: Cross, defaults: ['Other Medical']},
  {key: 'smile', label: 'Smile', icon: Smile, defaults: ['Dentist']},
  {key: 'dumbbell', label: 'Dumbbell', icon: Dumbbell, defaults: ['Fitness']},
  {key: 'piggy-bank', label: 'Piggy bank', icon: PiggyBank, defaults: ['Savings']},
  {key: 'wallet', label: 'Wallet', icon: Wallet, defaults: ['Loan Repayment', 'Auto Payment']},
  {key: 'scale', label: 'Scales', icon: Scale, defaults: ['Financial & Legal Services']},
  {key: 'receipt-text', label: 'Receipt', icon: ReceiptText, defaults: ['Financial Fees']},
  {key: 'banknote-arrow-down', label: 'Cash withdrawal', icon: BanknoteArrowDown, defaults: ['Cash & ATM']},
  {key: 'shield-check', label: 'Shield with check', icon: ShieldCheck, defaults: ['Insurance']},
  {key: 'scroll-text', label: 'Document', icon: ScrollText, defaults: ['Taxes']},
  {key: 'gavel', label: 'Gavel', icon: Gavel, defaults: ['Fines']},
  {key: 'shapes', label: 'Shapes', icon: Shapes, groups: ['Other']},
  {key: 'ellipsis', label: 'Three dots', icon: Ellipsis, defaults: ['Miscellaneous']},
  {key: 'file-check', label: 'Checked document', icon: FileCheck, defaults: ['Check']},
  {key: 'briefcase-business', label: 'Briefcase', icon: BriefcaseBusiness, groups: ['Business']},
  {key: 'megaphone', label: 'Megaphone', icon: Megaphone, defaults: ['Advertising & Promotion']},
  {key: 'users-round', label: 'People', icon: UsersRound, defaults: ['Employee Wages & Contract Labor']},
  {key: 'plane-takeoff', label: 'Airplane takeoff', icon: PlaneTakeoff, defaults: ['Business Travel & Meals']},
  {key: 'truck', label: 'Truck', icon: Truck, defaults: ['Business Auto Expenses']},
  {key: 'shield', label: 'Shield', icon: Shield, defaults: ['Business Insurance']},
  {key: 'paperclip', label: 'Paperclip', icon: Paperclip, defaults: ['Office Supplies & Expenses']},
  {key: 'building-2', label: 'Office building', icon: Building2, defaults: ['Office Rent']},
  {key: 'package', label: 'Package', icon: Package, defaults: ['Postage & Shipping']},
  {key: 'arrow-left-right', label: 'Transfer arrows', icon: ArrowLeftRight, groups: ['Transfers']},
  {key: 'repeat-2', label: 'Repeat arrows', icon: Repeat2, defaults: ['Transfer']},
  {key: 'credit-card', label: 'Credit card', icon: CreditCard, defaults: ['Credit Card Payment']},
  {key: 'sliders-horizontal', label: 'Sliders', icon: SlidersHorizontal, defaults: ['Balance Adjustments']},
  {key: 'arrow-up-right', label: 'Arrow out', icon: ArrowUpRight, defaults: ['Sell']},
  {key: 'arrow-down-left', label: 'Arrow in', icon: ArrowDownLeft, defaults: ['Buy']},
  {key: 'folder', label: 'Folder', icon: Folder},
  {key: 'tag', label: 'Tag', icon: Tag},
  {key: 'circle-help', label: 'Question mark', icon: CircleHelp},
];

export const categoryIcons = definitions.map(({icon, ...option}) => ({
  ...option, icon: {name: option.key, node: icon.node},
}));
type CategoryIconOption = (typeof categoryIcons)[number];

const byKey = new Map(categoryIcons.map(option => [option.key, option]));
const groupDefaults = new Map(categoryIcons.flatMap(option => (option.groups ?? []).map(name => [normalizeMatch(name), option] as const)));
const categoryDefaults = new Map(categoryIcons.flatMap(option => (option.defaults ?? []).map(name => [normalizeMatch(name), option] as const)));

export function categoryIcon(category?: CategoryAppearance | null): CategoryIconOption {
  if (!category) return byKey.get('circle-help')!;
  const selected = category.icon ? byKey.get(category.icon) : undefined;
  if (selected) return selected;
  const name = normalizeMatch(category.name);
  const automatic = (category.group ? groupDefaults : categoryDefaults).get(name);
  return automatic ?? byKey.get(category.group ? 'folder' : category.kind === 'income' ? 'circle-dollar-sign'
    : category.kind === 'transfer' ? 'arrow-left-right' : 'tag')!;
}

export function filterCategoryIcons(query: string): readonly CategoryIconOption[] {
  const terms = normalizeMatch(query).split(' ').filter(Boolean);
  return categoryIcons.filter(option => {
    const keywords = normalizeMatch([option.label, ...(option.defaults ?? []), ...(option.groups ?? [])].join(' '));
    return terms.every(term => keywords.includes(term));
  });
}
