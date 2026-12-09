import { FormSelect } from './form-select';
import { FormSwitch } from './form-switch';
import { Component, effect, inject, signal } from '@angular/core';
import { Icon } from './icon';
import { Categories } from './categories';
import { categoryLabel, dateLabel, money, type Rule, type Transaction } from './finance';
import { PreviewStore } from './preview-store';
import { Modal } from './ui';
import { errorText, minor } from './workflow-tools';

interface RulePreview { preview: string; count: number; categoryId: string; rows: Omit<Transaction, 'icon'>[] }

@Component({
  selector: 'daymark-category-settings',
  imports: [FormSelect, FormSwitch, Modal, Categories, Icon],
  template: `
      <div class="settings-layout">
        <daymark-categories />
        <section class="panel settings-card" aria-labelledby="settings-rules">
          <header class="panel-heading settings-heading">
            <div>
              <h2 id="settings-rules">Category rules</h2>
              <p class="secondary">Categorize or flag transactions by merchant, account, or amount.</p>
            </div>
            <button class="button primary" type="button" (click)="open()"><svg lucideIcon="plus"></svg>Add rule</button>
          </header>
          <ul class="rule-list">
            @for (rule of store.profile().rules; track rule.id) {
              <li class="rule-row" [class.off]="!rule.enabled">
                <span class="account-name">
                  <strong>{{ rule.phrase || 'Account or amount' }}</strong>
                  <small>{{ matchLabel(rule) }}{{ rule.enabled ? '' : ' · off' }}{{ rule.fromCorrection ? ' · saved from a correction' : '' }}</small>
                </span>
                <svg lucideIcon="arrow-right" aria-hidden="true"></svg>
                <span class="account-name">
                  <strong>{{ leafName(rule.categoryId) }}</strong>
                  @if (parentName(rule.categoryId); as parent) { <small>{{ parent }}</small> }
                </span>
                <span class="rule-actions">
                  @if (store.live) {
                    <button class="text-action" type="button" (click)="previewRule(rule)">Preview<span class="sr-only"> matches for {{ rule.phrase || 'account or amount' }}</span></button>
                  }
                  <button daymarkSwitch [checked]="rule.enabled"
                    [attr.aria-label]="'Rule for ' + (rule.phrase || 'account or amount')"
                    [title]="rule.enabled ? 'Turn rule off' : 'Turn rule on'" (click)="toggleRule(rule)"></button>
                  <button type="button" class="icon-button setting-icon-button" [attr.aria-label]="'Edit rule for ' + rule.phrase"
                    [title]="'Edit rule for ' + rule.phrase" (click)="open(rule)"><svg lucideIcon="edit"></svg></button>
                  <button type="button" class="icon-button setting-icon-button delete-icon" [attr.aria-label]="'Delete rule for ' + rule.phrase"
                    [title]="'Delete rule for ' + rule.phrase" (click)="removing.set(rule)"><svg lucideIcon="delete"></svg></button>
                </span>
              </li>
            } @empty {
              <li class="empty">No category rules yet.</li>
            }
          </ul>
          <div class="rule-footer">
            @if (!store.live) { <button class="button" type="button" (click)="apply()">Apply rules to existing transactions</button> }
            <p class="secondary">Manual category choices are preserved.</p>
            <p class="change-status" role="status">{{ status() }}</p>
          </div>
        </section>
      </div>
      @if (removing(); as rule) {
        <daymark-modal [title]="'Delete the rule for “' + (rule.phrase || 'Account or amount') + '”?'" (dismissed)="removing.set(null)">
          <p>Existing categories stay in place until you apply rules to those transactions again.</p>
          <div class="modal-actions">
            <button class="button" type="button" (click)="removing.set(null)">Cancel</button>
            <button class="button danger" type="button" (click)="remove(rule.id)">Delete rule</button>
          </div>
        </daymark-modal>
      }
      @if (preview(); as current) {
        <daymark-modal title="Preview rule matches" [context]="'“' + (current.rule.phrase || 'Account or amount') + '” · ' + matchLabel(current.rule)" (dismissed)="preview.set(null)">
          @if (current.result; as result) {
            <div class="rule-preview-summary">
              <strong>{{ result.count }} {{ result.count === 1 ? 'transaction would change' : 'transactions would change' }}</strong>
              <small>{{ result.count === 1 ? 'It moves' : 'They move' }} to {{ categoryName(result.categoryId) }}</small>
            </div>
            <ul class="rule-preview-rows">
              @for (row of result.rows; track row.id) {
                <li><span class="account-name"><strong>{{ row.merchant }}</strong><small>{{ dateLabel(row.date, true) }}</small></span>
                  <span class="amount">{{ money(row.amount, true, row.currency) }}</span></li>
              }
            </ul>
            <p class="secondary rule-preview-note">@if (result.count > result.rows.length) { Showing {{ result.rows.length }} of {{ result.count }} matches. }
              Manual categories and split transactions are preserved.</p>
            <div class="modal-actions">
              <button type="button" class="button" (click)="preview.set(null)">Cancel</button>
              <button type="button" class="button primary" [disabled]="!result.count || ruleBusy()" (click)="applyPreview(current.rule.id, result.preview)">Apply to history</button>
            </div>
          } @else if (ruleBusy()) { <p role="status" class="secondary">Finding matching transactions…</p> }
          @if (previewError()) { <p role="alert" class="form-error">{{ previewError() }}</p> }
        </daymark-modal>
      }
      @if (dialog()) {
        @let rule = editing();
        <daymark-modal [title]="rule ? 'Edit category rule' : 'Add category rule'" context="Decides the category when a transaction matches" (dismissed)="dialog.set(false)">
          <form class="form-stack workflow-form" (submit)="save($event, phrase.value, match.value, category.value, priority.valueAsNumber, account.value, minimum.value, maximum.value, flag.checked)">
            <div class="form-pair">
              <label class="workflow-field">Match type
                <daymark-select>
                  <select #match>
                    <option value="phrase" [selected]="!rule || rule.match === 'phrase'">Keyword or phrase</option>
                    <option value="merchant" [selected]="rule?.match === 'merchant'">Exact merchant</option>
                    @if (store.live) { <option value="any" [selected]="rule?.match === 'any'">Account or amount only</option> }
                  </select>
                </daymark-select>
              </label>
              <label class="workflow-field">Match text<input #phrase type="text" maxlength="80" [value]="rule?.phrase ?? ''" autocomplete="off" autofocus></label>
            </div>
            <div [hidden]="!store.live" class="workflow-form rule-filters">
              <label class="workflow-field">Account<daymark-select><select #account [value]="rule?.filters?.account_id ?? ''">
                <option value="">Any account</option>
                @for (entry of store.profile().accounts; track entry.id) { <option [value]="entry.id">{{ entry.name }}</option> }
              </select></daymark-select></label>
              <div class="form-pair">
                <label class="workflow-field"><span>Minimum amount <small>· Optional</small></span><input #minimum inputmode="decimal" placeholder="0.00" [value]="asInput(rule?.filters?.minimum)"></label>
                <label class="workflow-field"><span>Maximum amount <small>· Optional</small></span><input #maximum inputmode="decimal" placeholder="0.00" [value]="asInput(rule?.filters?.maximum)"></label>
              </div>
            </div>
            <div class="form-pair rule-assign">
              <label class="workflow-field">Assign category
                <daymark-select>
                  <select #category required>
                    <option value="" [selected]="!rule">Choose a category</option>
                    @for (entry of store.categoryChoices(); track entry.id) {
                      <option [value]="entry.id" [selected]="entry.id === rule?.categoryId">{{ categoryName(entry.id) }}</option>
                    }
                  </select>
                </daymark-select>
              </label>
              <label class="workflow-field">Priority<input #priority type="number" required min="0" max="100" [value]="rule?.priority ?? 10" aria-describedby="priority-help"></label>
            </div>
            <p class="secondary field-hint" id="priority-help">Exact merchant matches come first. Higher priority wins within the same match type.</p>
            <div [hidden]="!store.live">
              <label class="check-line rule-flag"><input #flag type="checkbox" [checked]="rule?.filters?.flag_review ?? false"> Flag matching transactions for review</label>
            </div>
            @if (error()) { <p class="form-error" role="alert">{{ error() }}</p> }
            <div class="modal-actions">
              <button class="button" type="button" (click)="dialog.set(false)">Cancel</button>
              <button class="button primary" type="submit">{{ rule ? 'Save rule' : 'Add rule' }}</button>
            </div>
          </form>
        </daymark-modal>
      }
  `,
})
export default class CategorySettings {
  readonly store = inject(PreviewStore);
  readonly dialog = signal(false);
  readonly editing = signal<Rule | null>(null);
  readonly removing = signal<Rule | null>(null);
  readonly error = signal('');
  readonly status = signal('');
  readonly ruleBusy = signal(false);
  readonly previewError = signal('');
  readonly preview = signal<{rule: Rule; result: RulePreview | null} | null>(null);
  readonly money = money;
  readonly dateLabel = dateLabel;

  constructor() {
    effect(() => {
      this.store.activeId();
      this.dialog.set(false);
      this.preview.set(null);
      this.removing.set(null);
    });
  }
  categoryName(id: string): string {
    return categoryLabel(this.store.profile().categories, id);
  }

  matchLabel(rule: Rule): string {
    return rule.match === 'merchant' ? 'Exact merchant' : rule.match === 'any' ? 'Account or amount' : 'Keyword';
  }

  leafName(id: string): string {
    return this.store.profile().categories.find(entry => entry.id === id)?.name ?? 'Uncategorized';
  }

  parentName(id: string): string {
    const categories = this.store.profile().categories;
    const parent = categories.find(entry => entry.id === id)?.parentId;
    return parent ? categories.find(entry => entry.id === parent)?.name ?? '' : '';
  }

  open(rule: Rule | null = null): void {
    this.error.set('');
    this.status.set('');
    this.editing.set(rule);
    this.dialog.set(true);
  }

  asInput(value: number | null | undefined): string { return value == null ? '' : (value / 100).toFixed(2); }

  async save(event: Event, phrase: string, match: string, category: string, priority: number, account: string,
    minimum: string, maximum: string, flag: boolean): Promise<void> {
    event.preventDefault();
    try {
      const message = await this.store.saveRule(phrase, match === 'merchant' || match === 'any' ? match : 'phrase',
        category, priority, this.editing()?.id, {account_id: account || null,
          minimum: minimum.trim() ? minor(minimum) : null, maximum: maximum.trim() ? minor(maximum) : null, flag_review: flag});
      this.error.set(message);
      if (!message) this.dialog.set(false);
    } catch (error) { this.error.set(errorText(error)); }
  }

  async previewRule(rule: Rule): Promise<void> {
    const profile = this.store.activeId();
    if (this.ruleBusy()) return;
    this.ruleBusy.set(true);
    this.preview.set({rule, result: null});
    this.previewError.set('');
    try {
      const result = await this.store.api.profile<RulePreview>(profile, 'GET', '/rules/' + rule.id + '/preview');
      if (profile === this.store.activeId() && this.preview()?.rule.id === rule.id) this.preview.set({rule, result});
    } catch (error) { if (profile === this.store.activeId()) this.previewError.set(errorText(error)); }
    finally { this.ruleBusy.set(false); }
  }

  async applyPreview(id: string, preview: string): Promise<void> {
    const profile = this.store.activeId();
    if (this.ruleBusy()) return;
    this.ruleBusy.set(true);
    this.previewError.set('');
    try {
      const result = await this.store.api.profile<{changed: number}>(profile, 'POST', '/rules/' + id + '/apply', {preview});
      if (profile === this.store.activeId()) {
        this.preview.set(null);
        this.status.set(result.changed + (result.changed === 1 ? ' transaction updated.' : ' transactions updated.'));
        await this.store.refresh();
      }
    } catch (error) { if (profile === this.store.activeId()) this.previewError.set(errorText(error)); }
    finally { this.ruleBusy.set(false); }
  }

  async remove(id: string): Promise<void> {
    const error = await this.store.removeRule(id);
    if (error) { this.status.set(error); this.removing.set(null); return; }
    this.removing.set(null);
    this.status.set('Rule deleted.');
  }

  async toggleRule(rule: Rule): Promise<void> {
    const error = await this.store.setRuleEnabled(rule.id, !rule.enabled);
    if (error) this.status.set(error);
  }

  async apply(): Promise<void> {
    let count: number;
    try { count = await this.store.applyCategoryRules(); }
    catch (error) { this.status.set(error instanceof Error ? error.message : 'Unable to apply rules.'); return; }
    this.status.set(count ? `${count} ${count === 1 ? 'transaction' : 'transactions'} recategorized.` : 'No category changes.');
  }
}
