import {Component, OnInit, inject, input, output, signal} from '@angular/core';
import {FormSelect} from './form-select';
import {LegalLinks} from './legal-links';
import type {BankStatus} from './live-api';
import {PreviewStore} from './preview-store';
import {errorText} from './workflow-tools';

export type AdditionalProvider = 'enablebank' | 'teller';

interface SetupStatus {
  enableBanking: {configured: boolean; callback: string};
  teller: {configured: boolean; environment: string};
}
interface TellerLink {
  id: string; nonce: string; applicationId: string; environment: string; enrollmentId: string | null;
}
interface TellerEnrollment {
  accessToken: string; user: {id: string}; enrollment: {id: string}; signatures: string[];
}
interface TellerConnectApi {
  setup(options: {
    applicationId: string; environment: string; enrollmentId?: string; nonce: string;
    products: string[]; selectAccount: string; onSuccess: (enrollment: TellerEnrollment) => void;
    onExit: () => void; onFailure: () => void;
  }): {open(): void};
}
type TellerWindow = Window & {TellerConnect?: TellerConnectApi};
const base = '/bank-providers';
const maxPemBytes = 16_000;

function loadTeller(): Promise<TellerConnectApi> {
  const browser = window as TellerWindow;
  if (browser.TellerConnect) return Promise.resolve(browser.TellerConnect);
  return new Promise((resolve, reject) => {
    const script = document.createElement('script');
    script.src = 'https://cdn.teller.io/connect/connect.js';
    script.referrerPolicy = 'no-referrer';
    script.addEventListener('load', () => {
      if (browser.TellerConnect) resolve(browser.TellerConnect);
      else reject(new Error('Teller Connect did not load.'));
    }, {once: true});
    script.addEventListener('error', () => {
      script.remove();
      reject(new Error('Teller Connect could not load. Try again.'));
    }, {once: true});
    document.head.appendChild(script);
  });
}

@Component({
  selector: 'daymark-bank-provider-setup',
  imports: [FormSelect, LegalLinks],
  styles: `
    .provider-fields { display: grid; gap: 14px; }
    .callback-address { display: flex; flex-wrap: wrap; gap: 8px 12px; align-items: center; }
    .callback-address code { overflow-wrap: anywhere; color: var(--muted); }
    .pem-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 12px; }
    .pem-filename { overflow-wrap: anywhere; }
  `,
  template: `
    @if (error()) { <p class="form-error" role="alert">{{ error() }}</p> }
    @if (status(); as config) {
      @if (provider() === 'enablebank') {
        @if (config.enableBanking.configured) {
          <p class="secondary"><strong>Application credentials verified.</strong> For a personal production app, activate it in Enable Banking before linking a bank here.</p>
          <p><a class="text-action" href="https://enablebanking.com/cp/applications" target="_blank" rel="noopener noreferrer">Open Enable Banking Control Panel</a></p>
          <form class="provider-fields" data-defer-pwa-update (submit)="$event.preventDefault(); startEnable()">
            <label class="workflow-field">Country
              <daymark-select><select #countryInput [disabled]="busy() || !!target()" (change)="changeCountry(countryInput.value)">
                @for (option of countries; track option.code) { <option [value]="option.code" [selected]="option.code === country()">{{ option.name }}</option> }
              </select></daymark-select>
            </label>
            @if (target(); as connection) {
              <p class="secondary">In your banking app, select the same accounts you linked to {{ connection.institution }}.</p>
            } @else {
              <label class="workflow-field">Institution
                <daymark-select><select #bankInput [value]="bank()" (change)="bank.set(bankInput.value)" [disabled]="loadingBanks() || busy()" required>
                  <option value="">{{ loadingBanks() ? 'Loading institutions…' : 'Choose your bank' }}</option>
                  @for (name of banks(); track name) { <option [value]="name">{{ name }}</option> }
                </select></daymark-select>
              </label>
              @if (!loadingBanks() && !banks().length) {
                <button type="button" class="text-action" (click)="changeCountry(country())">Reload institutions</button>
              }
            }
            <div class="modal-actions">
              <button class="button" type="button" [disabled]="busy()" (click)="back.emit()">Back</button>
              <button class="button primary" type="submit" [disabled]="busy() || (!target() && !bank())">
                {{ busy() ? 'Opening bank…' : target() ? 'Renew consent' : 'Continue to bank' }}
              </button>
            </div>
          </form>
          <button class="text-action" type="button" [disabled]="busy()" (click)="editCredentials()">Change application credentials</button>
        } @else {
          <p class="secondary">Register a production application in Enable Banking and activate it by linking your own accounts. For a test connection, register a Sandbox application instead.</p>
          <p><a class="text-action" href="https://enablebanking.com/docs/api/linked-accounts/" target="_blank" rel="noopener noreferrer">Enable Banking setup instructions</a></p>
          <div class="callback-address"><code>{{ config.enableBanking.callback }}</code>
            <button type="button" class="text-action" (click)="copy(config.enableBanking.callback)">{{ copied() ? 'Copied' : 'Copy redirect URL' }}</button>
          </div>
          <daymark-legal-links />
          <form class="provider-fields" #credentials data-defer-pwa-update (submit)="$event.preventDefault(); saveCredentials(credentials)">
            <label class="workflow-field">Application ID <input name="application_id" required autocomplete="off" maxlength="36" [disabled]="busy()"></label>
            <fieldset class="workflow-fieldset provider-fields">
              <legend>RSA private key</legend>
              @if (pasteKey()) {
                <label class="workflow-field">PEM contents
                  <textarea name="private_key" required autocomplete="off" spellcheck="false" rows="4" maxlength="16000" [disabled]="busy()"></textarea>
                </label>
                <div class="pem-actions">
                  <button class="text-action" type="button" [disabled]="busy()" (click)="changeKeyInput(false)">Use a .pem file instead</button>
                </div>
              } @else {
                <input #pem type="file" hidden accept=".pem,application/x-pem-file" [disabled]="busy()" (change)="selectPem(pem)">
                <div class="pem-actions">
                  <button class="button" type="button" [disabled]="busy()" (click)="pem.click()">{{ pemFile() ? 'Change file' : 'Choose .pem file' }}</button>
                  @if (pemFile(); as file) {
                    <button class="text-action" type="button" [disabled]="busy()" (click)="changeKeyInput(false)">Remove file</button>
                  }
                  <button class="text-action" type="button" [disabled]="busy()" (click)="changeKeyInput(true)">Paste key instead</button>
                </div>
                <small class="secondary pem-filename" role="status">{{ pemFile()?.name ?? 'Choose the file downloaded from Enable Banking.' }}</small>
              }
            </fieldset>
            <div class="modal-actions">
              <button class="button" type="button" [disabled]="busy()" (click)="back.emit()">Back</button>
              <button class="button primary" type="submit" [disabled]="busy() || (!pasteKey() && !pemFile())">{{ busy() ? 'Verifying…' : 'Save application' }}</button>
            </div>
          </form>
        }
      } @else {
        <p class="secondary">Connect a US bank or credit card to sync balances and posted transactions.</p>
        @if (!config.teller.configured) {
          <p class="secondary">Ask your Daymark administrator to configure the Teller application.</p>
        } @else if (config.teller.environment === 'sandbox') {
          <p class="preview-note">Teller Sandbox uses test accounts.</p>
        } @else if (config.teller.environment === 'development') {
          <p class="preview-note">Teller Development connects real accounts for testing. Each new bank login uses one enrollment.</p>
        }
        <div class="modal-actions">
          <button class="button" type="button" [disabled]="busy()" (click)="back.emit()">Back</button>
          <button class="button primary" type="button" [disabled]="busy() || !config.teller.configured" (click)="startTeller()">
            {{ busy() ? 'Waiting for Teller…' : target() ? 'Reconnect with Teller' : 'Open Teller Connect' }}
          </button>
        </div>
      }
    } @else if (error()) {
      <div class="modal-actions">
        <button class="button" type="button" (click)="back.emit()">Back</button>
        <button class="button primary" type="button" (click)="loadStatus()">Try again</button>
      </div>
    } @else {
      <p class="secondary" role="status">Loading connection settings…</p>
    }
  `,
})
export class BankProviderSetup implements OnInit {
  private readonly store = inject(PreviewStore);
  readonly provider = input.required<AdditionalProvider>();
  readonly target = input<BankStatus | null>(null);
  readonly back = output<void>();
  readonly connected = output<void>();
  readonly busy = signal(false);
  readonly status = signal<SetupStatus | null>(null);
  readonly error = signal('');
  readonly country = signal('PT');
  readonly bank = signal('');
  readonly banks = signal<string[]>([]);
  readonly loadingBanks = signal(false);
  readonly copied = signal(false);
  readonly pasteKey = signal(false);
  readonly pemFile = signal<File | null>(null);
  readonly countries = this.countryChoices();
  private bankRequest = 0;
  private profile = '';

  ngOnInit(): void {
    this.profile = this.store.activeId();
    this.country.set(this.target()?.country ?? 'PT');
    void this.loadStatus();
  }

  private countryChoices(): {code: string; name: string}[] {
    const regions = new Intl.DisplayNames(['en'], {type: 'region'});
    return 'AT BE BG HR CY CZ DK EE FI FR DE GR HU IS IE IT LV LI LT LU MT NL NO PL PT RO SK SI ES SE'.split(' ')
      .map(code => ({code, name: regions.of(code) ?? code})).sort((a, b) => a.name.localeCompare(b.name));
  }

  async loadStatus(): Promise<void> {
    this.error.set('');
    try {
      const status = await this.store.api.profile<SetupStatus>(this.profile, 'GET', base);
      this.status.set(status);
      if (this.provider() === 'enablebank' && status.enableBanking.configured && !this.target()) {
        await this.changeCountry(this.country());
      }
    } catch (error) { this.error.set(errorText(error)); }
  }

  async changeCountry(code: string): Promise<void> {
    const current = ++this.bankRequest;
    this.country.set(code);
    this.banks.set([]);
    this.bank.set('');
    this.error.set('');
    this.loadingBanks.set(true);
    try {
      const banks = await this.store.api.profile<string[]>(this.profile, 'GET', base + '/enable-banking/institutions?country=' + encodeURIComponent(code));
      if (current === this.bankRequest) this.banks.set(banks);
    } catch (error) {
      if (current === this.bankRequest) {
        this.error.set(errorText(error) + ' Check that your application is active in Enable Banking, then reload institutions.');
      }
    } finally {
      if (current === this.bankRequest) this.loadingBanks.set(false);
    }
  }

  editCredentials(): void {
    this.status.update(config => config && ({...config, enableBanking: {...config.enableBanking, configured: false}}));
  }

  async copy(url: string): Promise<void> {
    try {
      await navigator.clipboard.writeText(url);
      this.copied.set(true);
    } catch { this.error.set('Copy the redirect URL displayed above.'); }
  }

  changeKeyInput(paste: boolean): void {
    this.error.set('');
    this.pemFile.set(null);
    this.pasteKey.set(paste);
  }

  selectPem(input: HTMLInputElement): void {
    const file = input.files?.item(0);
    input.value = '';
    if (!file) return;
    this.error.set('');
    if (!file.name.toLowerCase().endsWith('.pem') || !file.size || file.size > maxPemBytes) {
      this.pemFile.set(null);
      this.error.set('Choose a .pem file up to 16 KB.');
      return;
    }
    this.pemFile.set(file);
  }

  async saveCredentials(form: HTMLFormElement): Promise<void> {
    const file = this.pemFile();
    const key = form.elements.namedItem('private_key') as HTMLTextAreaElement | null;
    const application = String(new FormData(form).get('application_id') ?? '').trim();
    if (!file && !key?.value.trim()) return;
    if (!this.begin()) return;
    try {
      const privateKey = ((file ? await file.text() : key?.value) ?? '').trim();
      if (this.profile !== this.store.activeId()) return;
      if (privateKey.length < 400 || privateKey.length > maxPemBytes || !/^-----BEGIN (?:RSA )?PRIVATE KEY-----/.test(privateKey)) {
        this.error.set('Choose or paste the RSA private key from Enable Banking.');
        return;
      }
      await this.store.api.profile(this.profile, 'PUT', base + '/enable-banking', {
        application_id: application, private_key: privateKey,
      });
      this.changeKeyInput(false);
      await this.loadStatus();
    } catch (error) { this.error.set(errorText(error)); }
    finally { if (key) key.value = ''; this.busy.set(false); }
  }

  async startEnable(): Promise<void> {
    if (!this.begin()) return;
    try {
      const target = this.target();
      const link = await this.store.api.profile<{url: string}>(this.profile, 'POST', base + '/enable-banking/links', {
        country: this.country(), bank: target?.institution ?? this.bank(), reconnect_item_id: target?.id,
      });
      window.location.assign(link.url);
    } catch (error) { this.error.set(errorText(error)); this.busy.set(false); }
  }

  async startTeller(): Promise<void> {
    if (!this.begin()) return;
    try {
      const [script, link] = await Promise.all([loadTeller(), this.store.api.profile<TellerLink>(
        this.profile, 'POST', base + '/teller/links', {reconnect_item_id: this.target()?.id})]);
      script.setup({
        applicationId: link.applicationId, environment: link.environment, nonce: link.nonce,
        enrollmentId: link.enrollmentId ?? undefined, products: ['balance', 'transactions'], selectAccount: 'multiple',
        onSuccess: enrollment => void this.finishTeller(link.id, enrollment),
        onExit: () => this.busy.set(false),
        onFailure: () => { this.error.set('Teller could not connect this bank.'); this.busy.set(false); },
      }).open();
    } catch (error) { this.error.set(errorText(error)); this.busy.set(false); }
  }

  private begin(): boolean {
    if (this.busy() || this.profile !== this.store.activeId()) return false;
    this.busy.set(true);
    this.error.set('');
    return true;
  }

  private async finishTeller(id: string, entry: TellerEnrollment): Promise<void> {
    try {
      await this.store.api.profile(this.profile, 'POST', base + '/teller/links/' + id + '/complete', {
        access_token: entry.accessToken, user_id: entry.user.id, enrollment_id: entry.enrollment.id, signatures: entry.signatures,
      });
      this.connected.emit();
    } catch (error) { this.error.set(errorText(error)); }
    finally { this.busy.set(false); }
  }
}
