import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideNoopAnimations } from '@angular/platform-browser/animations';
import { MatSnackBar } from '@angular/material/snack-bar';
import { ActivatedRoute, convertToParamMap, provideRouter } from '@angular/router';
import { AuthService } from '../../../core/auth/auth.service';
import { pendingLabels } from '../../../core/services/offboarding.service';
import { OffboardingDetailComponent } from './offboarding-detail.component';
import { OffboardingListComponent } from './offboarding-list.component';

const URL = '/api/v1/offboardings';
const TASK = {
  id: 't1', title: 'Encerrar o e-mail', is_required: true, status: 'PENDING', responsible: null, due_date: '2020-01-01',
  note: null, completed_by: null, completed_at: null
};
const process = (over = {}) => ({
  id: 'p1', status: 'OPEN', employee: { id: 'e1', name: 'Ana Lima', registration_number: 'A-1' }, planned_date: null,
  responsible: null, created_at: '2026-12-01T12:00:00Z', closed_at: null, tasks_total: 1, tasks_done: 0,
  pending: { employee_active: true, account_open: true, assets: 1, tasks: 1 }, opened_by: null, closed_by: null,
  cancel_reason: null, has_account: true, tasks: [TASK],
  assets_pending: [{ asset_id: 'a1', tag: 'PAT-1', name: 'Notebook', status: 'IN_USE' }], assets_returned: [], ...over
});
const READY = { pending: { employee_active: false, account_open: false, assets: 0, tasks: 0 }, assets_pending: [] };

describe('Desligamento operacional', () => {
  let backend: HttpTestingController;
  let fixture: ComponentFixture<OffboardingDetailComponent>;
  let granted: string[];
  const q = <T extends HTMLElement>(id: string) => fixture.nativeElement.querySelector(`[data-testid="${id}"]`) as T;
  const render = async () => {
    fixture.changeDetectorRef.markForCheck();
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();
  };
  const open = async (data = process()) => {
    fixture = TestBed.createComponent(OffboardingDetailComponent);
    // o aviso na tela segura o teste pelos segundos em que fica visível
    vi.spyOn(fixture.componentRef.injector.get(MatSnackBar), 'open').mockReturnValue(undefined as never);
    fixture.detectChanges();
    backend.expectOne(`${URL}/responsibles`).flush([{ id: 'u1', name: 'Gil' }]);
    backend.expectOne(`${URL}/p1`).flush(data);
    backend.expectOne(`${URL}/p1/history`).flush([]);
    await render();
  };
  const choose = (el: HTMLSelectElement, value: string) => {
    el.value = value;
    el.dispatchEvent(new Event('change'));
  };

  beforeEach(async () => {
    granted = ['organization.employees.update', 'identity.users.update'];
    await TestBed.configureTestingModule({
      imports: [OffboardingDetailComponent, OffboardingListComponent],
      providers: [
        provideHttpClient(), provideHttpClientTesting(), provideNoopAnimations(), provideRouter([]),
        { provide: ActivatedRoute, useValue: { snapshot: { paramMap: convertToParamMap({ id: 'p1' }) } } }
      ]
    }).compileComponents();
    vi.spyOn(TestBed.inject(AuthService), 'hasPermission').mockImplementation((p: string) => granted.includes(p));
    backend = TestBed.inject(HttpTestingController);
  });
  afterEach(() => vi.restoreAllMocks());

  it('mostra o que falta e só deixa concluir sem pendências', async () => {
    await open();
    expect(q('missing').textContent).toContain('1 equipamento(s) por devolver');
    expect(q<HTMLButtonElement>('complete').disabled).toBe(true);
    expect(q('assets-pending').textContent).toContain('PAT-1');
    expect(q('task').textContent).toContain('atrasada');
  });

  it('conclui quando está tudo certo e a tela vira só leitura', async () => {
    await open(process(READY));
    q('complete').click();
    backend.expectOne({ method: 'POST', url: `${URL}/p1/complete` })
      .flush(process({ status: 'COMPLETED', pending: null, closed_at: '2026-12-02T12:00:00Z', assets_pending: [] }));
    backend.expectOne(`${URL}/p1/history`).flush([{ id: 'h', event_type: 'offboarding.completed', created_at: '2026-12-02T12:00:00Z' }]);
    await render();
    expect(q('status').textContent).toContain('Concluído');
    expect(q('history').textContent).toContain('Processo concluído');
    expect(q('complete')).toBeNull();
    expect(q<HTMLSelectElement>('task-status').disabled).toBe(true);
  });

  it('dispensar tarefa sem justificativa não chega a ser enviado', async () => {
    await open();
    choose(q<HTMLSelectElement>('task-status'), 'NOT_APPLICABLE');
    backend.expectNone(`${URL}/p1/tasks/t1`);
    backend.expectOne(`${URL}/p1`).flush(process());
    backend.expectOne(`${URL}/p1/history`).flush([]);
    q<HTMLInputElement>('task-note').value = 'não tinha e-mail';
    choose(q<HTMLSelectElement>('task-status'), 'NOT_APPLICABLE');
    expect(backend.expectOne(`${URL}/p1/tasks/t1`).request.body).toEqual({ status: 'NOT_APPLICABLE', note: 'não tinha e-mail' });
  });

  it('desligar pede confirmação e exige as permissões do desligamento', async () => {
    await open();
    const ask = vi.spyOn(window, 'confirm').mockReturnValue(false);
    q('execute').click();
    backend.expectNone(`${URL}/p1/execute`);
    ask.mockReturnValue(true);
    q('execute').click();
    backend.expectOne(`${URL}/p1/execute`).flush(process(READY));
    backend.expectOne(`${URL}/p1/history`).flush([]);
    await render();
    expect(q('execute')).toBeNull();

    granted = ['organization.employees.update'];
    await open();
    expect(q('execute')).toBeNull();
    await open(process({ has_account: false }));
    expect(q('execute')).toBeTruthy();
  });

  it('cancelar exige motivo', async () => {
    await open();
    q('cancel').click();
    await render();
    expect(q<HTMLButtonElement>('cancel-confirm').disabled).toBe(true);
    q<HTMLInputElement>('cancel-reason').value = 'engano';
    q('cancel-reason').dispatchEvent(new Event('input'));
    await render();
    q('cancel-confirm').click();
    expect(backend.expectOne(`${URL}/p1/cancel`).request.body).toEqual({ reason: 'engano' });
  });

  it('erro ao salvar recarrega o que está gravado', async () => {
    await open();
    choose(q<HTMLSelectElement>('responsible'), 'u1');
    backend.expectOne(`${URL}/p1`).flush({}, { status: 409, statusText: 'x' });
    backend.expectOne({ method: 'GET', url: `${URL}/p1` }).flush(process());
    backend.expectOne(`${URL}/p1/history`).flush([]);
    await render();
    expect(q<HTMLSelectElement>('responsible').value).toBe('');
  });

  it('lista: abre nos processos em andamento, filtra e distingue falha de vazio', () => {
    const list = TestBed.createComponent(OffboardingListComponent);
    list.detectChanges();
    const first = backend.expectOne((r) => r.url === URL);
    expect(first.request.params.get('status')).toBe('OPEN');
    first.flush([process()], { headers: { 'X-Total-Count': '1' } });
    list.detectChanges();
    expect(list.nativeElement.textContent).toContain('colaborador ainda ativo');
    list.componentInstance.status = '';
    list.componentInstance.load();
    const all = backend.expectOne((r) => r.url === URL);
    expect(all.request.params.has('status')).toBe(false);
    all.flush({}, { status: 500, statusText: 'x' });
    list.detectChanges();
    expect(list.nativeElement.querySelector('[data-testid="state-error"]')).toBeTruthy();
    expect(list.nativeElement.textContent).not.toContain('Nenhum processo');
  });

  it('sem pendências não lista nada', () => {
    expect(pendingLabels(READY.pending)).toEqual([]);
    expect(pendingLabels(null)).toEqual([]);
  });
});
