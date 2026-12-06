import { Component, inject, signal } from '@angular/core';
import { Icon } from './icon';
import { Categories } from './categories';
import { categoryLabel, type Rule } from './finance';
import { McpSettings } from './mcp-settings';
import { MonarchImport } from './monarch-import';
import { PreviewStore } from './preview-store';
import { Modal, PageTitle } from './ui';

@Component({
  selector: 'daymark-settings',
  imports: [PageTitle, Modal, Categories, Icon, McpSettings, MonarchImport],
  template: `
    <daymark-page-title title="Settings" [context]="store.profile().name + ' · Finance profile'" />
    @if (store.isOwner()) {
      <div class="settings-layout">
        <daymark-categories />
        <section class="panel settings-panel" aria-labelledby="settings-rules">
          <header class="panel-heading settings-heading">
            <h2 id="settings-rules">Category rules</h2>
            <button class="button" type="button" (click)="open()"><svg lucideIcon="plus"></svg>Add rule</button>
          </header>
          <p class="secondary">Automatically categorize new transactions by merchant or keyword.</p>
          <ul class="rule-list">
            @for (rule of store.profile().rules; track rule.id) {
              <li class="rule-row">
                <div>
                  <strong>{{ rule.phrase }}</strong>
                  <p class="secondary">{{ rule.match === 'merchant' ? 'Exact merchant' : 'Keyword' }} · {{ categoryName(rule.categoryId) }}</p>
                  @if (rule.fromCorrection) { <p class="secondary">Saved from a correction</p> }
                </div>
                <div class="rule-actions">
                  <button type="button" class="rule-switch" role="switch" [attr.aria-checked]="rule.enabled"
                    [attr.aria-label]="'Rule for ' + rule.phrase" [title]="rule.enabled ? 'Turn rule off' : 'Turn rule on'"
                    (click)="toggleRule(rule)"><span>{{ rule.enabled ? 'On' : 'Off' }}</span><i></i></button>
                  <button type="button" class="icon-button setting-icon-button" [attr.aria-label]="'Edit rule for ' + rule.phrase"
                    [title]="'Edit rule for ' + rule.phrase" (click)="open(rule)"><svg lucideIcon="edit"></svg></button>
                  <button type="button" class="icon-button setting-icon-button delete-icon" [attr.aria-label]="'Delete rule for ' + rule.phrase"
                    [title]="'Delete rule for ' + rule.phrase" (click)="removing.set(rule)"><svg lucideIcon="delete"></svg></button>
                </div>
              </li>
            } @empty {
              <li>No category rules yet.</li>
            }
          </ul>
          <div class="rule-footer">
            <button class="button" type="button" (click)="apply()">Apply rules to existing transactions</button>
            <p class="secondary">Manual category choices are preserved.</p>
            <p class="change-status" role="status">{{ status() }}</p>
          </div>
        </section>
      </div>
      @if (store.live) {
        <section class="panel settings-panel" aria-labelledby="settings-data">
          <header class="panel-heading settings-heading">
            <h2 id="settings-data">Data</h2>
            <button class="button" type="button" [disabled]="!store.profile().accounts.length" (click)="importProfile.set(store.activeId())">Import history</button>
          </header>
          <p class="secondary">{{ store.profile().accounts.length ? 'Import transactions or balance history from a Monarch CSV.' : 'Connect an account before importing history.' }}</p>
          @if (importNote()?.profile === store.activeId()) { <p class="change-status" role="status">{{ importNote()?.message }}</p> }
        </section>
        <daymark-mcp-settings />
        @if (importProfile() === store.activeId()) {
          <daymark-monarch-import (closed)="importProfile.set(null)" (imported)="imported($event)" />
        }
      }
      @if (removing(); as rule) {
        <daymark-modal title="Delete category rule" (dismissed)="removing.set(null)">
          <p>Delete the rule for <strong>{{ rule.phrase }}</strong>?</p>
          <p class="secondary">Existing categories stay in place until you apply rules to those transactions again.</p>
          <div class="modal-actions">
            <button class="button" type="button" (click)="removing.set(null)">Cancel</button>
            <button class="button danger" type="button" (click)="remove(rule.id)">Delete rule</button>
          </div>
        </daymark-modal>
      }
      @if (dialog()) {
        @let rule = editing();
        <daymark-modal [title]="rule ? 'Edit category rule' : 'Add category rule'" (dismissed)="dialog.set(false)">
          <form class="form-stack" (submit)="save($event, phrase.value, match.value, category.value, priority.valueAsNumber)">
            <label>Match type
              <span class="select-wrap"><select #match>
                <option value="phrase" [selected]="rule?.match !== 'merchant'">Keyword or phrase</option>
                <option value="merchant" [selected]="rule?.match === 'merchant'">Exact merchant</option>
              </select><svg lucideIcon="chevron-down"></svg></span>
            </label>
            <label>Match text<input #phrase type="text" required maxlength="80" [value]="rule?.phrase ?? ''" autocomplete="off" autofocus></label>
            <label>Assign category
              <span class="select-wrap"><select #category required>
                <option value="" [selected]="!rule">Choose a category</option>
                @for (entry of store.categoryChoices(); track entry.id) {
                  <option [value]="entry.id" [selected]="entry.id === rule?.categoryId">{{ categoryName(entry.id) }}</option>
                }
              </select><svg lucideIcon="chevron-down"></svg></span>
            </label>
            <label>Priority<input #priority type="number" required min="0" max="100" [value]="rule?.priority ?? 10" aria-describedby="priority-help"></label>
            <p class="secondary" id="priority-help">Exact merchant matches come first. Higher priority wins within the same match type.</p>
            @if (error()) { <p class="form-error" role="alert">{{ error() }}</p> }
            <div class="modal-actions">
              <button class="button" type="button" (click)="dialog.set(false)">Cancel</button>
              <button class="button primary" type="submit">{{ rule ? 'Save rule' : 'Add rule' }}</button>
            </div>
          </form>
        </daymark-modal>
      }
    } @else {
      <section class="panel settings-panel"><p>This profile is shared with you for viewing.</p></section>
    }
  `,
})
export default class Settings {
  readonly store = inject(PreviewStore);
  readonly dialog = signal(false);
  readonly editing = signal<Rule | null>(null);
  readonly removing = signal<Rule | null>(null);
  readonly error = signal('');
  readonly status = signal('');
  readonly importProfile = signal<string | null>(null);
  readonly importNote = signal<{ profile: string; message: string } | null>(null);

  imported(result: { imported: number; skipped: number }): void {
    this.importProfile.set(null);
    this.importNote.set({ profile: this.store.activeId(), message: `Imported ${result.imported} · Skipped ${result.skipped}` });
  }

  categoryName(id: string): string {
    return categoryLabel(this.store.profile().categories, id);
  }

  open(rule: Rule | null = null): void {
    this.error.set('');
    this.status.set('');
    this.editing.set(rule);
    this.dialog.set(true);
  }

  async save(event: Event, phrase: string, match: string, category: string, priority: number): Promise<void> {
    event.preventDefault();
    const message = await this.store.saveRule(phrase, match === 'merchant' ? 'merchant' : 'phrase', category, priority, this.editing()?.id);
    this.error.set(message);
    if (!message) this.dialog.set(false);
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
