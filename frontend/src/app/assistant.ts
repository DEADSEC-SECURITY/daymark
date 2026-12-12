import { Component, DestroyRef, ElementRef, Injector, afterNextRender, inject, input, signal, viewChild } from '@angular/core';
import { money } from './finance';
import { Icon } from './icon';
import { PreviewStore } from './preview-store';
import { errorText } from './workflow-tools';

export interface AssistantConfig { provider: string; model: string; policy: string; web: boolean; }
interface Draft {
  categoryId: string; category: string; currency: string; month: string; amount: number; previous: number | null;
}
interface Reply {
  answer: string; tools: string[]; sources: {title: string; url: string}[]; draft: Draft | null;
}
interface Turn extends Reply { question: string; search: string; saved?: boolean; }

const toolNames: Record<string, string> = {
  list_accounts: 'Accounts', get_overview: 'Overview', get_portfolio: 'Investments',
  spending_summary: 'Spending', search_transactions: 'Transactions', get_budget: 'Budget',
  list_goals: 'Goals', draft_budget: 'Budget draft',
};

@Component({
  selector: 'daymark-assistant',
  imports: [Icon],
  templateUrl: './assistant.html',
  styleUrl: './assistant.css',
})
export class Assistant {
  readonly store = inject(PreviewStore);
  private readonly profile = this.store.activeId();
  private readonly destroy = inject(DestroyRef);
  private readonly injector = inject(Injector);
  readonly config = input.required<AssistantConfig>();
  readonly dialog = viewChild.required<ElementRef<HTMLDialogElement>>('dialog');
  readonly composer = viewChild.required<ElementRef<HTMLTextAreaElement>>('composer');
  readonly thread = viewChild.required<ElementRef<HTMLElement>>('thread');
  readonly turns = signal<Turn[]>([]);
  readonly message = signal('');
  readonly search = signal('');
  readonly useWeb = signal(false);
  readonly pending = signal('');
  readonly saving = signal(false);
  readonly error = signal('');
  readonly money = money;
  readonly examples = [
    {icon: 'reports', text: 'Where did I spend the most this month?'},
    {icon: 'cash-flow', text: 'How diversified are my investments?'},
    {icon: 'goal', text: 'How close am I to my savings goals?'},
  ];

  open(): void {
    this.dialog().nativeElement.showModal();
    this.composer().nativeElement.focus();
    this.scroll();
  }

  clear(): void {
    this.turns.set([]);
    this.message.set('');
    this.search.set('');
    this.useWeb.set(false);
    this.error.set('');
    this.composer().nativeElement.focus();
  }

  private scroll(): void {
    if (this.destroy.destroyed) return;
    afterNextRender(() => {
      const el = this.thread().nativeElement;
      el.scrollTop = el.scrollHeight;
    }, {injector: this.injector});
  }

  tools(turn: Turn): string {
    return [...new Set(turn.tools.map(tool => toolNames[tool]))].join(' · ');
  }

  onKey(event: KeyboardEvent): void {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      void this.send();
    }
  }

  async send(): Promise<void> {
    const question = this.message().trim();
    const search = this.useWeb() && this.config().web ? this.search().trim() : '';
    if (!question || this.pending() || this.saving() || this.store.activeId() !== this.profile) return;
    if (this.config().web && this.useWeb() && !search) {
      this.error.set('Enter a public search query or turn off Web search.');
      return;
    }
    this.error.set('');
    this.pending.set(question);
    this.message.set('');
    this.scroll();
    try {
      const reply = await this.store.api.profile<Reply>(this.profile, 'POST', '/ai/assistant', {
        question, search, policy: this.config().policy,
        history: this.turns().slice(-4).map(({question, answer}) => ({question, answer})),
      });
      this.turns.update(turns => [...turns, {question, search, ...reply}]);
      this.search.set('');
      this.useWeb.set(false);
    } catch (error) {
      this.message.set(question);
      this.error.set(errorText(error));
    } finally {
      this.pending.set('');
      this.scroll();
    }
  }

  async save(draft: Draft): Promise<void> {
    if (this.saving() || this.pending() || this.store.activeId() !== this.profile || this.turns().at(-1)?.draft !== draft) return;
    this.error.set('');
    this.saving.set(true);
    try {
      const {categoryId, month, currency, amount} = draft;
      await this.store.api.profile(this.profile, 'PUT', '/budgets/' + encodeURIComponent(categoryId),
        {month, currency, amount, expected_amount: draft.previous});
      this.turns.update(turns => turns.map(turn => turn.draft === draft ? {...turn, saved: true} : turn));
      this.store.budgetRevision.update(value => value + 1);
    } catch (error) {
      this.error.set(errorText(error));
    } finally {
      this.saving.set(false);
    }
  }
}
