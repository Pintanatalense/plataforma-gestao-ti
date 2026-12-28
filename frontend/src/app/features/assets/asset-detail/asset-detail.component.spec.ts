import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideRouter } from '@angular/router';
import { provideAnimationsAsync } from '@angular/platform-browser/animations/async';
import { AssetDetailComponent } from './asset-detail.component';
import { Attachment } from '../../../core/services/attachments.service';

describe('AssetDetailComponent', () => {
  let component: AssetDetailComponent;
  let fixture: ComponentFixture<AssetDetailComponent>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [AssetDetailComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
        provideAnimationsAsync()
      ]
    }).compileComponents();

    fixture = TestBed.createComponent(AssetDetailComponent);
    component = fixture.componentInstance;
    await fixture.whenStable();
  });

  it('should create', () => {
    expect(component).toBeTruthy();
  });

  it('should detect when signed responsibility statement is attached', () => {
    expect(component.hasSignedStatement).toBe(false);

    const mockAttachments: Attachment[] = [
      {
        id: '1',
        filename: 'manual_usuario.docx',
        content_type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        size_bytes: 12345,
        entity_type: 'ASSET',
        entity_id: 'a1',
        uploaded_by_id: null,
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString()
      }
    ];

    component.attachments = mockAttachments;
    expect(component.hasSignedStatement).toBe(false);

    const signedDoc: Attachment = {
      id: '2',
      filename: 'termo_responsabilidade_assinado.pdf',
      content_type: 'application/pdf',
      size_bytes: 54321,
      entity_type: 'ASSET',
      entity_id: 'a1',
      uploaded_by_id: null,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString()
    };

    component.attachments = [...mockAttachments, signedDoc];
    expect(component.hasSignedStatement).toBe(true);
    expect(component.signedStatementFile?.id).toBe('2');
  });

  it('should return employee and unit display names correctly', () => {
    expect(component.getEmployeeName(null)).toBe('Nenhum (Em Estoque)');
    expect(component.getUnitName(undefined)).toBe('N/A');
  });

  it('transferência não oferece quem já está com o ativo nem desligados', () => {
    const person = (id: string, is_active = true) => ({ id, name: id, registration: id, sector_id: 's', is_active });
    component.asset = { id: 'a1', tag: 'PAT-1', name: 'Notebook', employee_id: 'ana', status: 'IN_USE' } as never;
    component.employees = [person('ana'), person('bia'), person('caio', false)] as never;
    component.openModal('transfer');
    expect(component.actionForm.value.employee_id).toBe('');
    expect(component.recipients.map((e) => e.id)).toEqual(['bia']);
    component.confirmTransfer();
    const backend = TestBed.inject(HttpTestingController);
    backend.expectNone('/api/v1/movements/a1/transfer');
    component.actionForm.patchValue({ employee_id: 'bia' });
    component.confirmTransfer();
    expect(backend.expectOne('/api/v1/movements/a1/transfer').request.body.employee_id).toBe('bia');
  });

  it('devolução com dano exige descrição', () => {
    component.asset = { id: 'a1', tag: 'PAT-1', name: 'Notebook', employee_id: 'ana', status: 'IN_USE' } as never;
    component.openModal('return');
    component.actionForm.patchValue({ condition: 'DAMAGED' });
    component.confirmReturn();
    const backend = TestBed.inject(HttpTestingController);
    backend.expectNone('/api/v1/movements/a1/return');
    component.actionForm.patchValue({ notes: 'tela trincada' });
    component.confirmReturn();
    expect(backend.expectOne('/api/v1/movements/a1/return').request.body).toEqual({ notes: 'tela trincada', condition: 'DAMAGED' });
  });
});
