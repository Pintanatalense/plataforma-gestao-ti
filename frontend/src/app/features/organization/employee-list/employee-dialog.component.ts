import { ChangeDetectorRef, Component, inject, OnInit } from '@angular/core';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { MAT_DIALOG_DATA, MatDialogModule, MatDialogRef } from '@angular/material/dialog';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { MatSelectModule } from '@angular/material/select';
import { MatButtonModule } from '@angular/material/button';
import { MatIconModule } from '@angular/material/icon';
import {
  EMPLOYEE_STATUS_LABELS,
  EMPLOYMENT_TYPE_LABELS,
  Employee,
  OrganizationService,
  Sector,
  employeeStatus
} from '../../../core/services/organization.service';

@Component({
  selector: 'app-employee-dialog',
  standalone: true,
  imports: [
    ReactiveFormsModule, MatDialogModule, MatFormFieldModule, MatInputModule, MatSelectModule, MatButtonModule,
    MatIconModule
  ],
  template: `
    <h2 mat-dialog-title>{{ data ? 'Editar' : 'Novo' }} Colaborador</h2>
    <mat-dialog-content>
      <form [formGroup]="form" class="dialog-form">
        <mat-form-field appearance="outline" class="wide">
          <mat-label>Nome completo</mat-label>
          <input matInput formControlName="name" required maxlength="255" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Matrícula</mat-label>
          <input matInput formControlName="registration" required maxlength="50" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Cargo</mat-label>
          <input matInput formControlName="job_title" required maxlength="255" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Unidade e setor</mat-label>
          <mat-select formControlName="sector_id" required>
            @for (sector of sectors; track sector.id) {
              <mat-option [value]="sector.id">{{ sector.unit?.name }} - {{ sector.name }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Gestor</mat-label>
          <mat-select formControlName="manager_id">
            <mat-option [value]="null">Sem gestor</mat-option>
            @for (person of managers; track person.id) {
              <mat-option [value]="person.id">{{ person.name }} ({{ person.registration }})</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline" class="wide">
          <mat-label>E-mail corporativo</mat-label>
          <input matInput type="email" formControlName="corporate_email" maxlength="255" />
          <mat-hint>Contato de trabalho. Não altera o e-mail de login.</mat-hint>
          @if (form.get('corporate_email')?.invalid) {
            <mat-error>E-mail inválido</mat-error>
          }
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Telefone / WhatsApp</mat-label>
          <input matInput formControlName="phone" placeholder="Ex: +5511999998888" maxlength="30" />
          <mat-icon matPrefix>phone</mat-icon>
          <mat-hint>Usado nas notificações por WhatsApp</mat-hint>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Ramal</mat-label>
          <input matInput formControlName="extension" maxlength="20" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Local de trabalho</mat-label>
          <input matInput formControlName="work_location" placeholder="Ex: 3º andar, remoto" maxlength="120" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Tipo de vínculo</mat-label>
          <mat-select formControlName="employment_type">
            <mat-option [value]="null">Não informado</mat-option>
            @for (type of employmentTypes; track type[0]) {
              <mat-option [value]="type[0]">{{ type[1] }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Admissão</mat-label>
          <input matInput type="date" formControlName="admission_date" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Fim previsto do vínculo</mat-label>
          <input matInput type="date" formControlName="expected_end_date" />
          <mat-hint>Informativo: não desliga sozinho</mat-hint>
        </mat-form-field>
        @if (data) {
          <mat-form-field appearance="outline" class="wide">
            <mat-label>Situação</mat-label>
            <mat-select formControlName="status" data-testid="employee-status">
              @for (status of statuses; track status[0]) {
                <mat-option [value]="status[0]">{{ status[1] }}</mat-option>
              }
            </mat-select>
          </mat-form-field>
          @if (statusHint) {
            <p class="access-hint wide" data-testid="status-hint">{{ statusHint }}</p>
          }
        }
      </form>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close>Cancelar</button>
      <button mat-flat-button color="primary" [disabled]="form.invalid" (click)="save()">Salvar</button>
    </mat-dialog-actions>
  `,
  styles: [
    `
      .dialog-form {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
        gap: 12px 16px;
        margin-top: 8px;
      }
      .wide { grid-column: 1 / -1; }
      .access-hint { margin: 0; font-size: 13px; }
    `
  ]
})
export class EmployeeDialogComponent implements OnInit {
  data = inject<Employee | null>(MAT_DIALOG_DATA);

  private fb = inject(FormBuilder);
  private orgService = inject(OrganizationService);
  private cdr = inject(ChangeDetectorRef);
  dialogRef = inject(MatDialogRef<EmployeeDialogComponent>);

  sectors: Sector[] = [];
  managers: Employee[] = [];
  readonly statuses = Object.entries(EMPLOYEE_STATUS_LABELS);
  readonly employmentTypes = Object.entries(EMPLOYMENT_TYPE_LABELS);
  private readonly initialStatus = this.data ? employeeStatus(this.data) : 'ATIVO';

  form = this.fb.group({
    name: [this.data?.name ?? '', Validators.required],
    registration: [this.data?.registration ?? '', Validators.required],
    job_title: [this.data?.job_title ?? '', Validators.required],
    sector_id: [this.data?.sector_id ?? '', Validators.required],
    manager_id: [this.data?.manager_id ?? null],
    corporate_email: [this.data?.corporate_email ?? '', Validators.email],
    phone: [this.data?.phone ?? ''],
    extension: [this.data?.extension ?? ''],
    work_location: [this.data?.work_location ?? ''],
    employment_type: [this.data?.employment_type ?? null],
    admission_date: [this.data?.admission_date ?? ''],
    expected_end_date: [this.data?.expected_end_date ?? ''],
    status: [this.initialStatus]
  });

  ngOnInit(): void {
    this.orgService.getSectors().subscribe((sectors) => {
      // o setor atual continua na lista mesmo desativado: sem ele, salvar trocaria o setor sem querer
      this.sectors = sectors.filter((s) => s.is_active || s.id === this.data?.sector_id);
      this.cdr.markForCheck();
    });
    this.orgService.getEmployees().subscribe((employees) => {
      this.managers = employees.filter(
        (e) => e.id !== this.data?.id && (employeeStatus(e) !== 'DESLIGADO' || e.id === this.data?.manager_id)
      );
      this.cdr.markForCheck();
    });
  }

  get statusHint(): string {
    const chosen = this.form.value.status;
    if (chosen === this.initialStatus) return '';
    if (chosen === 'DESLIGADO') {
      return 'Ao salvar, o colaborador será desligado e a conta de acesso dele, se houver, será encerrada.';
    }
    if (this.initialStatus === 'DESLIGADO') {
      return 'Só o cadastro volta. A conta de acesso continua encerrada até ser reativada em Usuários.';
    }
    return chosen === 'AFASTADO' ? 'O afastamento não altera o acesso ao sistema.' : '';
  }

  save() {
    if (this.form.invalid) return;
    const { status, ...fields } = this.form.getRawValue();
    // a situação só vai quando muda: repetir DESLIGADO seria um novo pedido de desligamento
    this.dialogRef.close(this.data && status !== this.initialStatus ? { ...fields, status } : fields);
  }
}
