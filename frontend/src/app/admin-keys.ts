import { Component, ElementRef, computed, effect, inject, input, signal, viewChild } from '@angular/core';
import { AdminData, KeySource, VehicleFlags } from './admin-data';
import { dateLabel, formatPrice } from './finance';
import { FormSwitch } from './form-switch';
import { FormSelect } from './form-select';
import { Icon, IconName } from './icon';
import { LiveApi } from './live-api';
import { errorText } from './workflow-tools';

interface KeyCheck { label: string; value: string; note: string; ok: boolean }

// One outside service whose key Daymark holds. To list another, add an entry to `services` in AdminKeysPage.
export interface KeyService {
  id: string;
  name: string;
  use: string;
  about: string;
  icon: IconName;
  source: KeySource;
  // Server variables that supply the key when none is saved in Daymark.
  env: readonly string[];
  // What stops working without a key.
  missing: string;
  // Overrides the Connected / Not set up pill.
  status?: {label: string; ok: boolean};
  manage?: {
    endpoint: string;
    saveHint: string;
    saved: string;
    signupUrl?: string;
    signupLabel?: string;
    keyLabel?: string;
    secretField?: string;
    extra?: {name: string; label: string; type: 'text' | 'email'; value?: string | null};
    optionalSecret?: boolean;
    canReset?: boolean;
    resetField?: 'useServerKey' | 'useServerSettings';
    checks?(result: unknown): KeyCheck[];
  };
}

interface FinnhubCheck {
  symbol: string;
  quote: {price: string; date: string} | null;
  companyName: string | null;
}

function finnhubChecks(result: unknown): KeyCheck[] {
  const test = result as FinnhubCheck;
  return [
    test.quote
      ? {label: 'Live quote', ok: true, value: `${test.symbol} ${formatPrice(test.quote.price, 'USD')}`,
          note: 'As of ' + dateLabel(test.quote.date, true)}
      : {label: 'Live quote', ok: false, value: 'Unavailable', note: `Finnhub did not return a quote for ${test.symbol}.`},
    test.companyName
      ? {label: 'Company profile', ok: true, value: test.companyName, note: ''}
      : {label: 'Company profile', ok: false, value: 'Unavailable', note: `Finnhub did not return a profile for ${test.symbol}.`},
  ];
}

@Component({
  selector: 'li[daymarkAdminKey]',
  imports: [Icon, FormSwitch],
  templateUrl: './admin-keys.html',
  styleUrl: './admin-settings.css',
})
export class AdminKeyRow {
  private readonly api = inject(LiveApi);
  private readonly data = inject(AdminData);
  private readonly keyField = viewChild<ElementRef<HTMLInputElement>>('key');
  private readonly opener = viewChild<ElementRef<HTMLButtonElement>>('open');
  readonly service = input.required<KeyService>({alias: 'daymarkAdminKey'});
  readonly editing = signal(false);
  readonly pending = signal<'save' | 'test' | 'reset' | 'vehicles' | null>(null);
  readonly checks = signal<KeyCheck[] | null>(null);
  readonly error = signal('');
  readonly notice = signal('');
  readonly vehicles = computed(() => this.service().id === 'carapi' ? this.data.settings()?.vehicles : undefined);
  readonly vehicleDraft = signal<VehicleFlags | null>(null);
  readonly vehicleOptions: ReadonlyArray<{flag: keyof VehicleFlags; label: string}> = [
    {flag: 'vinLookup', label: 'NHTSA VIN lookup'},
    {flag: 'plateLookup', label: 'U.S. plate lookup'},
    {flag: 'estimates', label: 'Live valuation previews'},
  ];
  readonly dateLabel = dateLabel;

  readonly status = computed(() => {
    const service = this.service();
    return service.status ?? (service.source ? {label: 'Connected', ok: true} : {label: 'Not set up', ok: false});
  });

  // Where the key comes from. With a `tail`, the server variable names are listed between the two parts.
  readonly origin = computed(() => {
    const {source, env, manage, missing} = this.service();
    const several = env.length > 1;
    if (source === 'daymark') return {lead: 'Key saved in Daymark and encrypted in the database.', tail: ''};
    if (source) {
      return {lead: several ? 'Keys read from' : 'Key read from', tail: manage
        ? 'on the server. A key saved here takes precedence.'
        : `when the API starts, so ${several ? 'they' : 'it'} can’t be changed here.`};
    }
    return manage ? {lead: 'No key yet. ' + missing, tail: ''}
      : {lead: missing + ' Set', tail: 'on the server, then restart the API.'};
  });

  constructor() {
    let returnFocus = false;
    // Keep keyboard focus on the row: into the field when it opens, back to the button that opened it after.
    // Each target is rendered after the signal changes, so this runs again once it exists.
    effect(() => {
      if (this.editing()) {
        this.keyField()?.nativeElement.focus();
        returnFocus = true;
      } else if (returnFocus && this.opener()) {
        this.opener()?.nativeElement.focus();
        returnFocus = false;
      }
    });
  }

  edit(open: boolean): void {
    this.error.set('');
    this.notice.set('');
    this.checks.set(null);
    if (open) this.vehicleDraft.set(null);
    this.editing.set(open);
  }

  async save(field: HTMLInputElement, form: HTMLFormElement): Promise<void> {
    const manage = this.service().manage;
    const apiKey = field.value.trim();
    if (!manage || this.pending() || (!apiKey && !manage.optionalSecret)) return;
    const payload: Record<string, string> = {};
    if (apiKey) payload[manage.secretField ?? 'apiKey'] = apiKey;
    if (manage.extra) {
      payload[manage.extra.name] = String(new FormData(form).get(manage.extra.name) ?? '').trim();
    }
    this.start('save');
    try {
      await this.update(manage.endpoint, payload);
      this.editing.set(false);
      this.notice.set(manage.saved);
    } catch (error) {
      this.error.set(errorText(error));
      // The field was disabled while the key was checked, which drops focus. Put it back for another try.
      setTimeout(() => field.focus());
    } finally {
      field.value = '';
      this.pending.set(null);
    }
  }

  async test(): Promise<void> {
    const manage = this.service().manage;
    if (!manage?.checks || this.pending()) return;
    this.start('test');
    try {
      this.checks.set(manage.checks(await this.api.request('POST', manage.endpoint + '/test')));
    } catch (error) {
      this.error.set(errorText(error));
    } finally {
      this.pending.set(null);
    }
  }

  async reset(): Promise<void> {
    const manage = this.service().manage;
    if (!manage?.canReset || this.pending()) return;
    this.start('reset');
    try {
      await this.update(manage.endpoint, {[manage.resetField ?? 'useServerKey']: true});
      this.editing.set(false);
      this.notice.set('Using the server configuration.');
    } catch (error) {
      this.error.set(errorText(error));
    } finally {
      this.pending.set(null);
    }
  }

  editVehicles(): void {
    const settings = this.vehicles();
    if (!settings) return;
    this.edit(false);
    const {vinLookup, plateLookup, estimates} = settings;
    this.vehicleDraft.set({vinLookup, plateLookup, estimates});
  }

  toggleVehicle(flag: keyof VehicleFlags): void {
    this.vehicleDraft.update(draft => draft && {...draft, [flag]: !draft[flag]});
  }

  async saveVehicles(useServer: boolean): Promise<void> {
    const flags = this.vehicleDraft();
    if (!flags || this.pending()) return;
    this.start('vehicles');
    try {
      await this.update('/api/admin/vehicles', useServer ? {useServerSettings: true} : {flags});
      this.vehicleDraft.set(null);
      this.notice.set(useServer ? 'Using server vehicle settings.' : 'Vehicle settings saved.');
    } catch (error) {
      this.error.set(errorText(error));
    } finally {
      this.pending.set(null);
    }
  }

  private async update(endpoint: string, payload: object): Promise<void> {
    await this.api.request('PUT', endpoint, payload);
    await this.data.load();
    if (this.service().id === 'plaid') await this.api.initialize();
  }

  private start(action: 'save' | 'test' | 'reset' | 'vehicles'): void {
    this.pending.set(action);
    this.notice.set('');
    this.error.set('');
    this.checks.set(null);
  }
}

@Component({
  selector: 'daymark-admin-keys',
  imports: [AdminKeyRow, FormSelect, Icon],
  styleUrl: './admin-settings.css',
  template: `
    <section class="panel settings-card admin-card admin-page" aria-labelledby="admin-keys-title">
      <header class="admin-intro">
        <h2 id="admin-keys-title">API keys</h2>
        <p class="secondary">Keys Daymark uses to reach outside services. They work for every profile on this installation.</p>
      </header>
      <ul class="admin-keys">
        @for (service of services(); track service.id) {
          <li [daymarkAdminKey]="service"></li>
        }
        <li>
          <details class="key-card">
            <summary class="button"><svg lucideIcon="accounts"></svg>Teller bank connections</summary>
            <p class="secondary">{{ teller()?.source ? 'Configured · ' + teller()?.environment : 'Set up a US bank connection provider.' }}</p>
            <form class="form-stack" #tellerForm data-defer-pwa-update (submit)="$event.preventDefault(); saveTeller(tellerForm)">
              <label class="workflow-field">Application ID
                <input name="application_id" [value]="teller()?.applicationId ?? ''" placeholder="app_…" autocomplete="off" required>
              </label>
              <label class="workflow-field">Environment
                <daymark-select><select name="environment" #environment [value]="tellerMode() ?? teller()?.environment ?? 'sandbox'"
                    (change)="tellerMode.set(environment.value)">
                  <option value="sandbox">Sandbox</option><option value="development">Development</option><option value="production">Production</option>
                </select></daymark-select>
              </label>
              <label class="workflow-field">Token signing public key
                <textarea name="signing_key" rows="2" required maxlength="1024" spellcheck="false" autocomplete="off"></textarea>
              </label>
              @if ((tellerMode() ?? teller()?.environment ?? 'sandbox') !== 'sandbox') {
                <label class="workflow-field">mTLS certificate
                  <textarea name="certificate" required rows="3" maxlength="16000" spellcheck="false" autocomplete="off"></textarea>
                </label>
                <label class="workflow-field">mTLS private key
                  <textarea name="private_key" required rows="3" maxlength="16000" spellcheck="false" autocomplete="off"></textarea>
                </label>
              }
              @if (tellerError()) { <p class="form-error" role="alert">{{ tellerError() }}</p> }
              @if (tellerNote()) { <p class="secondary" role="status">{{ tellerNote() }}</p> }
              <div class="modal-actions">
                @if (teller()?.source === 'daymark') {
                  <button type="button" class="button" [disabled]="tellerBusy()" (click)="resetTeller()">Use server settings</button>
                }
                <button class="button primary" type="submit" [disabled]="tellerBusy()">Save Teller application</button>
              </div>
            </form>
          </details>
        </li>
      </ul>
    </section>
  `,
})
export default class AdminKeysPage {
  readonly data = inject(AdminData);
  private readonly api = inject(LiveApi);
  private readonly session = this.api.session;
  readonly teller = computed(() => this.data.settings()?.integrations.teller);
  readonly tellerMode = signal<string | null>(null);
  readonly tellerBusy = signal(false);
  readonly tellerError = signal('');
  readonly tellerNote = signal('');

  async saveTeller(form: HTMLFormElement): Promise<void> {
    const fields = new FormData(form);
    await this.updateTeller('PUT', Object.fromEntries(fields));
    form.querySelectorAll('textarea').forEach(field => field.value = '');
  }

  async resetTeller(): Promise<void> { await this.updateTeller('DELETE'); }

  private async updateTeller(method: 'PUT' | 'DELETE', body?: object): Promise<void> {
    if (this.tellerBusy()) return;
    this.tellerBusy.set(true);
    this.tellerError.set('');
    this.tellerNote.set('');
    try {
      await this.api.request(method, '/api/admin/teller', body);
      await this.data.load();
      this.tellerMode.set(null);
      this.tellerNote.set(method === 'PUT' ? 'Teller application saved.' : 'Using server settings.');
    } catch (error) { this.tellerError.set(errorText(error)); }
    finally { this.tellerBusy.set(false); }
  }

  readonly services = computed<KeyService[]>(() => {
    const settings = this.data.settings();
    const session = this.session();
    const plaid = settings?.integrations?.plaid;
    const brevo = settings?.integrations?.email;
    const plaidConfigured = plaid ? !!(plaid.clientIdSource && plaid.secretSource) : session?.plaidConfigured === true;
    const plaidProduction = (plaid?.environment ?? session?.plaidEnvironment) === 'production';
    return [
      {
        id: 'finnhub', name: 'Finnhub', use: 'Market data', icon: 'trending-up',
        about: 'Looks up U.S. stocks and ETFs, refreshes quotes for manual holdings, and fills in company profiles.',
        source: settings?.finnhubSource ?? null,
        env: ['DAYMARK_FINNHUB_API_KEY'],
        missing: 'Holdings keep their last recorded values until you add one.',
        manage: {
          endpoint: '/api/admin/finnhub',
          saveHint: 'Daymark checks the key with a live AAPL quote before saving it.',
          saved: 'Key saved. Finnhub returned a live quote.',
          signupUrl: 'https://finnhub.io/register', signupLabel: 'Get a free key',
          canReset: settings?.finnhubSource === 'daymark',
          checks: finnhubChecks,
        },
      },
      {
        id: 'plaid', name: 'Plaid', use: 'Bank connections', icon: 'accounts',
        about: plaidProduction ? 'Links real institutions.' : 'Links Plaid’s test banks with synthetic balances and transactions.',
        source: plaidConfigured ? plaid?.secretSource ?? 'server' : null,
        env: ['DAYMARK_PLAID_CLIENT_ID', 'DAYMARK_PLAID_SECRET'],
        missing: 'People can’t link a bank until the keys are set.',
        status: !plaidConfigured ? undefined : {label: plaidProduction ? 'Production' : 'Sandbox', ok: plaidProduction},
        manage: {
          endpoint: '/api/admin/integrations/plaid', keyLabel: 'Plaid secret', secretField: 'secret',
          extra: {name: 'clientId', label: 'Plaid client ID', type: 'text'},
          saveHint: 'Use the credentials for the Plaid environment shown here. Existing connections need credentials from the same Plaid team.',
          saved: 'Plaid credentials saved.', canReset: plaid?.secretSource === 'daymark',
          resetField: 'useServerSettings',
        },
      },
      {
        id: 'brevo', name: 'Brevo', use: 'Email fallback', icon: 'mail',
        about: 'Sends Daymark email when no SMTP server is configured.',
        source: brevo?.keySource ?? null,
        env: ['DAYMARK_BREVO_API_KEY', 'DAYMARK_BREVO_SENDER_EMAIL'],
        missing: 'Add a Brevo key and a verified sender address to enable this fallback.',
        status: brevo?.keySource && !brevo.senderEmail ? {label: 'Sender needed', ok: false} : undefined,
        manage: {
          endpoint: '/api/admin/integrations/email',
          extra: {name: 'senderEmail', label: 'Verified sender email', type: 'email', value: brevo?.senderEmail},
          saveHint: brevo?.keySource ? 'Leave blank to keep the current Brevo key.' : 'Use an API key from Brevo.',
          optionalSecret: !!brevo?.keySource,
          saved: 'Brevo settings saved.', canReset: brevo?.keySource === 'daymark' || brevo?.senderSource === 'daymark',
          resetField: 'useServerSettings',
        },
      },
      {
        id: 'carapi', name: 'CarAPI.dev', use: 'Vehicle data', icon: 'car',
        about: 'Looks up U.S. plates and provides resale valuation previews.',
        source: settings?.vehicles?.keySource ?? null,
        env: ['DAYMARK_CARAPI_API_KEY'],
        missing: 'Manual valuations and enabled NHTSA VIN lookup are available without a CarAPI.dev key.',
        manage: {
          endpoint: '/api/admin/vehicles',
          saveHint: 'A CarAPI.dev key is required for plate lookup and live valuation previews.',
          saved: 'CarAPI.dev key saved.', canReset: settings?.vehicles?.keySource === 'daymark',
        },
      },
      ...[
        {id: 'coingecko', name: 'CoinGecko', use: 'Crypto quotes',
         about: 'Updates the EUR value of manual crypto holdings when automatic quotes are enabled.',
         saveHint: 'Use a CoinGecko Demo API key.'},
        {id: 'marketcheck', name: 'MarketCheck', use: 'Motorcycle and RV prices',
         about: 'Looks up U.S. dealer asking prices for the selected model and year.',
         saveHint: 'Use a key with access to motorcycle and RV inventory statistics.'},
        {id: 'rentcast', name: 'RentCast', use: 'Real estate estimates',
         about: 'Provides U.S. home value estimates and comparable sale listings.',
         saveHint: 'Use a key with access to the RentCast property valuation endpoint.'},
        {id: 'watchcharts', name: 'WatchCharts', use: 'Watch prices',
         about: 'Looks up used watch estimates by brand and reference.',
         saveHint: 'Use a key for a license that permits your installation’s use and sharing.'},
        {id: 'pricecharting', name: 'PriceCharting', use: 'Trading card prices',
         about: 'Looks up estimates for an exact card and grade.',
         saveHint: 'Use a key for a license that permits your installation’s use and sharing.'},
      ].map(provider => ({
        ...provider, icon: 'trending-up' as const,
        source: settings?.integrations?.assetPrices?.[provider.id] ?? null,
        env: [`DAYMARK_${provider.id.toUpperCase()}_API_KEY`],
        missing: 'Manual asset values are available.',
        manage: {
          endpoint: '/api/admin/integrations/' + provider.id,
          saveHint: provider.saveHint, saved: provider.name + ' key saved.',
          canReset: settings?.integrations?.assetPrices?.[provider.id] === 'daymark',
          resetField: 'useServerSettings' as const,
        },
      })),
    ];
  });
}
