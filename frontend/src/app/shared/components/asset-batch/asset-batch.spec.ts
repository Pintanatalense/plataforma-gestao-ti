import { ChangeDetectorRef, Type } from '@angular/core';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog';
import { DeliverAssetsDialogComponent } from './deliver-assets-dialog.component';
import { ReturnAssetsDialogComponent } from './return-assets-dialog.component';

const PERSON = { employeeId: 'e1', employeeName: 'Ana' };

describe('Entrega e devolução em lote', () => {
  let backend: HttpTestingController;
  let close: ReturnType<typeof vi.fn>;
  const open = <T>(type: Type<T>, data: object): ComponentFixture<T> => {
    close = vi.fn();
    TestBed.configureTestingModule({
      imports: [type],
      providers: [
        provideHttpClient(), provideHttpClientTesting(),
        { provide: MAT_DIALOG_DATA, useValue: { ...PERSON, ...data } }, { provide: MatDialogRef, useValue: { close } }
      ]
    });
    backend = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(type);
    fixture.detectChanges();
    return fixture;
  };
  const refresh = (f: ComponentFixture<unknown>) => {
    f.componentRef.injector.get(ChangeDetectorRef).markForCheck();
    f.detectChanges();
  };

  it('devolução: nada vem marcado, dano exige descrição e só o marcado é enviado', () => {
    const f = open(ReturnAssetsDialogComponent, {
      assets: [{ asset_id: 'a1', tag: 'PAT-1', name: 'Notebook' }, { asset_id: 'a2', tag: 'PAT-2', name: 'Monitor' }]
    });
    const dialog = f.componentInstance;
    const save = f.nativeElement.querySelector('[data-testid="batch-save"]') as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    dialog.rows[1].selected = true;
    dialog.rows[1].condition = 'DAMAGED';
    refresh(f);
    expect(save.disabled).toBe(true);
    dialog.rows[1].notes = ' tela trincada ';
    refresh(f);
    save.click();
    const request = backend.expectOne('/api/v1/movements/returns');
    expect(request.request.body).toEqual({
      employee_id: 'e1', items: [{ asset_id: 'a2', condition: 'DAMAGED', notes: 'tela trincada' }]
    });
    request.flush([]);
    expect(close).toHaveBeenCalledWith(true);
  });

  it('entrega: só oferece o que está livre ou reservado para a pessoa, e a recusa mantém a janela aberta', () => {
    const f = open(DeliverAssetsDialogComponent, {});
    backend.expectOne('/api/v1/assets').flush([
      { id: 'a1', tag: 'LIVRE', name: 'Notebook', status: 'IN_STOCK' },
      { id: 'a2', tag: 'DELA', name: 'Monitor', status: 'RESERVED', employee_id: 'e1' },
      { id: 'a3', tag: 'OUTRO', name: 'Mouse', status: 'RESERVED', employee_id: 'e2' },
      { id: 'a4', tag: 'USO', name: 'Celular', status: 'IN_USE', employee_id: 'e2' }
    ]);
    refresh(f);
    const rows = () => Array.from(f.nativeElement.querySelectorAll('[data-testid="deliver-row"] strong')).map((e) => (e as HTMLElement).textContent);
    expect(rows()).toEqual(['LIVRE', 'DELA']);
    f.componentInstance.toggle('a1');
    f.componentInstance.query = 'nada disso';
    refresh(f);
    expect(rows()).toEqual(['LIVRE']); // a busca não esconde o que já foi marcado
    f.nativeElement.querySelector('[data-testid="batch-save"]').click();
    const request = backend.expectOne('/api/v1/movements/deliveries');
    expect(request.request.body.asset_ids).toEqual(['a1']);
    request.flush({ error: { message: 'LIVRE: Ativo já está em uso' } }, { status: 409, statusText: 'x' });
    refresh(f);
    expect(f.nativeElement.querySelector('[data-testid="batch-error"]').textContent).toContain('Nada foi gravado');
    expect(close).not.toHaveBeenCalled();
  });
});
