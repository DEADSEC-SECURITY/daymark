import { Component, ElementRef, computed, effect, inject, input, signal, viewChild } from '@angular/core';
import { AdminData, KeySource } from './admin-data';
import { dateLabel, formatPrice } from './finance';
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
  // Keys saved from this page: `PUT endpoint {apiKey}` checks and stores one, `POST endpoint/test` checks the one in use.
  // Leave out for a service that is only configured on the server.
  manage?: {
    endpoint: string;
    saveHint: string;
    saved: string;
    signupUrl?: string;
    signupLabel?: string;
    checks(result: unknown): KeyCheck[];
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
  imports: [Icon],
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
  readonly pending = signal<'save' | 'test' | null>(null);
  readonly checks = signal<KeyCheck[] | null>(null);
  readonly error = signal('');
  readonly notice = signal('');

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
    this.editing.set(open);
  }

  async save(field: HTMLInputElement): Promise<void> {
    const manage = this.service().manage;
    const apiKey = field.value.trim();
    if (!manage || this.pending() || !apiKey) return;
    this.start('save');
    try {
      await this.api.request('PUT', manage.endpoint, {apiKey});
      // Reload first, so the row already shows the saved key when the form closes.
      await this.data.load();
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
    if (!manage || this.pending()) return;
    this.start('test');
    try {
      this.checks.set(manage.checks(await this.api.request('POST', manage.endpoint + '/test')));
    } catch (error) {
      this.error.set(errorText(error));
    } finally {
      this.pending.set(null);
    }
  }

  private start(action: 'save' | 'test'): void {
    this.pending.set(action);
    this.notice.set('');
    this.error.set('');
    this.checks.set(null);
  }
}

@Component({
  selector: 'daymark-admin-keys',
  imports: [AdminKeyRow],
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
      </ul>
    </section>
  `,
})
export default class AdminKeysPage {
  readonly data = inject(AdminData);
  private readonly session = inject(LiveApi).session;

  readonly services = computed<KeyService[]>(() => {
    const settings = this.data.settings();
    const session = this.session();
    const plaidConfigured = session?.plaidConfigured === true;
    const plaidProduction = session?.plaidEnvironment === 'production';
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
          checks: finnhubChecks,
        },
      },
      {
        id: 'plaid', name: 'Plaid', use: 'Bank connections', icon: 'accounts',
        about: plaidProduction ? 'Links real institutions.' : 'Links Plaid’s test banks with synthetic balances and transactions.',
        source: plaidConfigured ? 'server' : null,
        env: ['DAYMARK_PLAID_CLIENT_ID', 'DAYMARK_PLAID_SECRET'],
        missing: 'People can’t link a bank until the keys are set.',
        status: !plaidConfigured ? undefined : {label: plaidProduction ? 'Production' : 'Sandbox', ok: plaidProduction},
      },
    ];
  });
}
