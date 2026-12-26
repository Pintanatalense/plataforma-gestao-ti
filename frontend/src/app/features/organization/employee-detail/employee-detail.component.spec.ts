import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog';
import { provideNoopAnimations } from '@angular/platform-browser/animations';
import { ActivatedRoute, convertToParamMap, provideRouter } from '@angular/router';
import { BehaviorSubject } from 'rxjs';
import { AuthService } from '../../../core/auth/auth.service';
import { EmployeeDialogComponent } from '../employee-list/employee-dialog.component';
import { EmployeeList } from '../employee-list/employee-list.component';
import { EmployeeDetailComponent } from './employee-detail.component';

const BASE = '/api/v1/organization/employees';
const EMPLOYEE = {
  id: 'e1', name: 'Ana Lima', registration: 'A-1', job_title: 'Analista', sector_id: 's1', is_active: true, status: 'ATIVO',
  corporate_email: 'ana@empresa.com', sector: { id: 's1', name: 'Financeiro' }, unit: { id: 'u1', name: 'Matriz' }
};
const record = (over = {}, employee = {}) => ({
  employee: { ...EMPLOYEE, ...employee }, manager: { id: 'g1', name: 'Gil Gestor', registration_number: 'G' },
  subordinates_count: 0, account: { id: 'c1', email: 'login@outro.com', is_active: true },
  sections: { account: true, assets: true }, assets_in_custody: 1, assets_reserved: 0, ...over
});
const CUSTODY = { asset_id: 'a1', tag: 'PAT-1', name: 'Notebook', status: 'IN_USE', received_at: '2026-01-02T12:00:00Z' };

describe('Ficha do colaborador', () => {
  let fixture: ComponentFixture<EmployeeDetailComponent>;
  let backend: HttpTestingController;
  let params: BehaviorSubject<ReturnType<typeof convertToParamMap>>;
  const el = () => fixture.nativeElement as HTMLElement;
  const settle = async () => {
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();
  };
  const openTab = async (label: string) => {
    const tab = Array.from(el().querySelectorAll<HTMLElement>('[role="tab"]')).find((t) => t.textContent?.includes(label));
    tab!.click();
    await settle();
  };

  beforeEach(async () => {
    params = new BehaviorSubject(convertToParamMap({ id: 'e1' }));
    await TestBed.configureTestingModule({
      imports: [EmployeeDetailComponent],
      providers: [
        provideHttpClient(), provideHttpClientTesting(), provideNoopAnimations(), provideRouter([]),
        { provide: ActivatedRoute, useValue: { paramMap: params } }
      ]
    }).compileComponents();
    backend = TestBed.inject(HttpTestingController);
    fixture = TestBed.createComponent(EmployeeDetailComponent);
    await settle();
  });

  it('mostra cadastro, conta separada do e-mail corporativo e equipamentos atuais e devolvidos', async () => {
    backend.expectOne(`${BASE}/e1/record`).flush(record());
    backend.expectOne(`${BASE}/e1/assets`).flush({
      current: [CUSTODY], reserved: [], returned: [{ ...CUSTODY, tag: 'PAT-9', returned_at: '2026-03-01T12:00:00Z', ended_by: 'RETURN' }]
    });
    backend.expectOne((r) => r.url === `${BASE}/e1/tickets`).flush([], { headers: { 'X-Total-Count': '0' } });
    backend.expectOne((r) => r.url === `${BASE}/e1/movements`).flush([]);
    await settle();
    expect(el().textContent).toContain('ana@empresa.com');
    expect(el().querySelector('[data-testid="account"]')!.textContent).toContain('login@outro.com');
    await openTab('Equipamentos');
    expect(el().querySelector('[data-testid="assets-current"]')!.textContent).toContain('PAT-1');
    const returned = el().querySelector('[data-testid="assets-returned"]')!.textContent!;
    expect(returned).toContain('PAT-9');
    expect(returned).toContain('Devolução');
  });

  it('sem permissão de ativos ou usuários: não pede nem mostra essas partes', async () => {
    backend.expectOne(`${BASE}/e1/record`).flush(
      record({ account: null, sections: { account: false, assets: false }, assets_in_custody: null })
    );
    backend.expectOne((r) => r.url === `${BASE}/e1/tickets`).flush([]);
    backend.expectNone(`${BASE}/e1/assets`);
    await settle();
    expect(el().querySelector('[data-testid="account"]')).toBeNull();
    expect(el().textContent).not.toContain('Equipamentos');
    expect(el().textContent).not.toContain('Movimentações');
    expect(el().querySelector('[data-testid="edit"]')).toBeNull();
  });

  it('avisa quando o desligado ainda tem equipamento', async () => {
    backend.expectOne(`${BASE}/e1/record`).flush(record({ assets_in_custody: 2 }, { is_active: false }));
    await settle();
    expect(el().querySelector('[data-testid="status"]')!.textContent).toContain('Desligado');
    expect(el().querySelector('[data-testid="pending-return"]')!.textContent).toContain('2 equipamento(s)');
  });

  describe('processo de desligamento', () => {
    const OFF = '2026-05-10T12:00:00Z';
    const open = async (employee: object, processes: object[]) => {
      vi.spyOn(TestBed.inject(AuthService), 'hasPermission').mockReturnValue(true);
      backend.expectOne(`${BASE}/e1/record`).flush(record({}, employee));
      const request = backend.expectOne((r) => r.url === '/api/v1/offboardings');
      expect(request.request.params.get('employee_id')).toBe('e1');
      request.flush(processes);
      await settle();
    };
    const has = (id: string) => !!el().querySelector(`[data-testid="${id}"]`);
    const off = { is_active: false, status: 'DESLIGADO', deactivated_at: OFF };
    const done = { id: 'p1', status: 'COMPLETED', closed_at: '2026-05-11T12:00:00Z' };

    it('desligamento já concluído: leva ao processo em vez de oferecer outro', async () => {
      await open(off, [done]);
      expect(el().querySelector('[data-testid="offboarding-done"]')!.getAttribute('href')).toBe('/offboardings/p1');
      expect(has('offboarding-start')).toBe(false);
    });

    it('processo em andamento tem preferência sobre um concluído', async () => {
      await open(off, [{ id: 'p2', status: 'OPEN', closed_at: null }, done]);
      expect(el().querySelector('[data-testid="offboarding-link"]')!.getAttribute('href')).toBe('/offboardings/p2');
      expect(has('offboarding-done')).toBe(false);
    });

    it('quem voltou, ou foi desligado de novo depois daquele processo, pode ter outro', async () => {
      await open({}, [done]);
      expect(has('offboarding-start')).toBe(true);
      params.next(convertToParamMap({ id: 'e2' }));
      backend.expectOne(`${BASE}/e2/record`).flush(record({}, { ...off, id: 'e2', deactivated_at: '2026-08-01T12:00:00Z' }));
      backend.expectOne((r) => r.url === '/api/v1/offboardings').flush([done]);
      await settle();
      expect(has('offboarding-start')).toBe(true);
    });

    it('processo cancelado não impede abrir outro, e a confirmação não diz que o desligado está ativo', async () => {
      await open(off, [{ ...done, status: 'CANCELED' }]);
      const ask = vi.spyOn(window, 'confirm').mockReturnValue(false);
      (el().querySelector('[data-testid="offboarding-start"]') as HTMLButtonElement).click();
      expect(ask.mock.calls[0][0]).toContain('já está desligada');
      expect(ask.mock.calls[0][0]).not.toContain('continua ativa');
    });
  });

  it('falha numa parte não derruba a ficha nem parece lista vazia', async () => {
    backend.expectOne(`${BASE}/e1/record`).flush(record());
    backend.expectOne((r) => r.url === `${BASE}/e1/tickets`).flush({}, { status: 500, statusText: 'x' });
    await settle();
    await openTab('Chamados');
    expect(el().querySelector('[data-testid="state-error"]')).toBeTruthy();
    expect(el().textContent).not.toContain('Nenhum chamado');
    expect(el().textContent).toContain('Ana Lima');
  });

  it('ao trocar de ficha, a resposta atrasada da anterior é ignorada', async () => {
    const slow = backend.expectOne(`${BASE}/e1/record`);
    params.next(convertToParamMap({ id: 'e2' }));
    backend.expectOne(`${BASE}/e2/record`).flush(record({}, { id: 'e2', name: 'Bia Souza' }));
    slow.flush(record());
    await settle();
    expect(el().querySelector('h1')!.textContent).toContain('Bia Souza');
  });
});

describe('Colaboradores — busca, filtros e páginas', () => {
  it('envia os filtros, volta à primeira página e ignora a resposta da busca antiga', async () => {
    await TestBed.configureTestingModule({
      imports: [EmployeeList],
      providers: [provideHttpClient(), provideHttpClientTesting(), provideNoopAnimations(), provideRouter([])]
    }).compileComponents();
    vi.spyOn(TestBed.inject(AuthService), 'hasPermission').mockReturnValue(false);
    const backend = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(EmployeeList);
    const list = fixture.componentInstance;
    fixture.detectChanges();
    const next = () => backend.expectOne((r) => r.url === BASE);
    next().flush([EMPLOYEE], { headers: { 'X-Total-Count': '60' } });
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('[data-testid="page-range"]').textContent).toContain('1–1 de 60');

    fixture.nativeElement.querySelector('[data-testid="next-page"]').click();
    const page2 = next();
    expect(page2.request.params.get('offset')).toBe('25');

    list.filters.q = '  ana ';
    list.filters.status = 'AFASTADO';
    list.applyFilters();
    expect(page2.cancelled).toBe(true);
    const search = next();
    expect(search.request.params.get('q')).toBe('ana');
    expect(search.request.params.get('status')).toBe('AFASTADO');
    expect(search.request.params.get('offset')).toBe('0');
    expect(search.request.params.has('unit_id')).toBe(false);
    search.flush([]);
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Nenhum colaborador encontrado com esses filtros.');
  });
});

describe('Diálogo de colaborador — situação', () => {
  const open = async (data: unknown) => {
    const close = vi.fn();
    await TestBed.configureTestingModule({
      imports: [EmployeeDialogComponent],
      providers: [
        provideHttpClient(), provideHttpClientTesting(), provideNoopAnimations(),
        { provide: MAT_DIALOG_DATA, useValue: data }, { provide: MatDialogRef, useValue: { close } }
      ]
    }).compileComponents();
    const fixture = TestBed.createComponent(EmployeeDialogComponent);
    fixture.detectChanges();
    return { dialog: fixture.componentInstance, close, fixture };
  };

  it('só envia a situação quando ela muda, e avisa o efeito no acesso', async () => {
    const { dialog, close, fixture } = await open(EMPLOYEE);
    dialog.save();
    expect('status' in close.mock.calls[0][0]).toBe(false);
    dialog.form.patchValue({ status: 'DESLIGADO' });
    fixture.changeDetectorRef.markForCheck();
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('[data-testid="status-hint"]').textContent).toContain('será encerrada');
    dialog.save();
    expect(close.mock.calls[1][0].status).toBe('DESLIGADO');
  });

  it('cadastro antigo inativo com situação ATIVO aparece como desligado', async () => {
    const { dialog, close } = await open({ ...EMPLOYEE, is_active: false });
    expect(dialog.form.value.status).toBe('DESLIGADO');
    dialog.form.patchValue({ status: 'ATIVO' });
    dialog.save();
    expect(close.mock.calls[0][0].status).toBe('ATIVO');
  });
});
