import { ComponentType } from '@angular/cdk/portal';
import { DatePipe, NgTemplateOutlet } from '@angular/common';
import { ChangeDetectorRef, Component, DestroyRef, OnInit, inject } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { MatButtonModule } from '@angular/material/button';
import { MatDialog, MatDialogModule } from '@angular/material/dialog';
import { MatIconModule } from '@angular/material/icon';
import { MatSnackBar, MatSnackBarModule } from '@angular/material/snack-bar';
import { MatTabsModule } from '@angular/material/tabs';
import { Observable } from 'rxjs';
import { AuthService } from '../../../core/auth/auth.service';
import { apiErrorMessage } from '../../../core/http/api-error';
import { ASSET_STATUS_LABELS, CONDITION_LABELS, MOVEMENT_LABELS, TICKET_STATUS_LABELS } from '../../../core/i18n/asset-labels';
import {
  Custody,
  EmployeeAssets,
  EmployeeCenterService,
  EmployeeMovement,
  EmployeeRecord,
  EmployeeTicket,
  Page
} from '../../../core/services/employee-center.service';
import { OFFBOARDING_PERMISSION, OffboardingService, OffboardingSummary } from '../../../core/services/offboarding.service';
import {
  EMPLOYEE_STATUS_LABELS,
  EMPLOYMENT_TYPE_LABELS,
  OrganizationService,
  employeeStatus
} from '../../../core/services/organization.service';
import { DeliverAssetsDialogComponent } from '../../../shared/components/asset-batch/deliver-assets-dialog.component';
import { ReturnAssetsDialogComponent } from '../../../shared/components/asset-batch/return-assets-dialog.component';
import { LoadStateComponent } from '../../../shared/components/load-state/load-state.component';
import { EmployeeDialogComponent } from '../employee-list/employee-dialog.component';

const PAGE = 50;

/** Estado de uma parte da ficha: cada uma carrega e falha sozinha. */
interface Section<T> {
  loading: boolean;
  error: string | null;
  items: T[];
  total: number;
}

const emptySection = <T>(): Section<T> => ({ loading: true, error: null, items: [], total: 0 });

/** Ficha individual do colaborador (ADR-028, Entrega 2). As partes sem permissão não são pedidas nem exibidas. */
@Component({
  selector: 'app-employee-detail',
  standalone: true,
  imports: [
    DatePipe, NgTemplateOutlet, RouterLink, MatButtonModule, MatDialogModule, MatIconModule, MatSnackBarModule,
    MatTabsModule, LoadStateComponent
  ],
  templateUrl: './employee-detail.component.html',
  styleUrls: ['./employee-detail.component.scss']
})
export class EmployeeDetailComponent implements OnInit {
  private route = inject(ActivatedRoute);
  private center = inject(EmployeeCenterService);
  private organization = inject(OrganizationService);
  private offboarding = inject(OffboardingService);
  private router = inject(Router);
  private auth = inject(AuthService);
  private dialog = inject(MatDialog);
  private snackBar = inject(MatSnackBar);
  private cdr = inject(ChangeDetectorRef);
  private destroyRef = inject(DestroyRef);

  id = '';
  record: EmployeeRecord | null = null;
  isLoading = true;
  loadError: string | null = null;

  assets: EmployeeAssets | null = null;
  assetsError: string | null = null;
  tickets = emptySection<EmployeeTicket>();
  movements = emptySection<EmployeeMovement>();

  /** Processo aberto desta pessoa; o botão de iniciar só aparece quando se sabe que não há um. */
  openProcessId: string | null = null;
  /** Processo concluído que tratou o desligamento atual: não faz sentido oferecer outro. */
  completedProcessId: string | null = null;
  canStartOffboarding = false;
  starting = false;

  readonly assetStatus = ASSET_STATUS_LABELS;
  readonly conditionLabels = CONDITION_LABELS;
  readonly movementLabels = MOVEMENT_LABELS;
  readonly ticketStatus = TICKET_STATUS_LABELS;

  ngOnInit(): void {
    this.route.paramMap.pipe(takeUntilDestroyed(this.destroyRef)).subscribe((params) => {
      this.id = params.get('id') ?? '';
      this.record = null;
      this.assets = null;
      this.openProcessId = null;
      this.completedProcessId = null;
      this.canStartOffboarding = false;
      this.load();
    });
  }

  load(): void {
    const id = this.id;
    this.isLoading = !this.record;
    this.loadError = null;
    this.center.record(id).subscribe({
      next: (record) => {
        if (id !== this.id) return; // já abriu outra ficha
        this.record = record;
        this.isLoading = false;
        this.loadTickets();
        this.loadOffboarding();
        if (record.sections.assets) {
          this.loadAssets();
          this.loadMovements();
        }
        this.cdr.markForCheck();
      },
      error: (err) => {
        if (id !== this.id) return;
        this.isLoading = false;
        this.loadError = apiErrorMessage(err, 'Não foi possível abrir a ficha.');
        this.cdr.markForCheck();
      }
    });
  }

  loadAssets(): void {
    const id = this.id;
    this.assetsError = null;
    this.center.assets(id).subscribe({
      next: (assets) => {
        if (id !== this.id) return;
        this.assets = assets;
        this.cdr.markForCheck();
      },
      error: (err) => {
        if (id !== this.id) return;
        this.assetsError = apiErrorMessage(err, 'Não foi possível carregar os equipamentos.');
        this.cdr.markForCheck();
      }
    });
  }

  private loadOffboarding(): void {
    if (!this.can(OFFBOARDING_PERMISSION)) return;
    const id = this.id;
    // vêm os abertos primeiro
    this.offboarding.list({ employee_id: id }, 50, 0).subscribe({
      next: ({ items }) => {
        if (id !== this.id) return;
        this.openProcessId = items.find((p) => p.status === 'OPEN')?.id ?? null;
        this.completedProcessId = items.find((p) => p.status === 'COMPLETED' && this.closedCurrentOffboarding(p))?.id ?? null;
        this.canStartOffboarding = !this.openProcessId && !this.completedProcessId;
        this.cdr.markForCheck();
      },
      error: () => {} // atalho: o processo continua acessível pelo menu Desligamentos
    });
  }

  /** Quem voltou e foi desligado de novo depois daquele processo pode precisar de outro. */
  private closedCurrentOffboarding(process: OffboardingSummary): boolean {
    const since = this.record?.employee.deactivated_at;
    return this.status === 'DESLIGADO' && (!since || !process.closed_at || new Date(process.closed_at) >= new Date(since));
  }

  startOffboarding(): void {
    const effect = this.status === 'DESLIGADO'
      ? 'a pessoa já está desligada, e o processo acompanha o que falta.'
      : 'a pessoa continua ativa até você executar o desligamento.';
    if (!confirm(`Abrir o processo de desligamento? Isso cria o checklist; ${effect}`)) {
      return;
    }
    this.starting = true;
    this.offboarding.open(this.id).subscribe({
      next: (process) => this.router.navigate(['/offboardings', process.id]),
      error: (err) => {
        this.starting = false;
        this.snackBar.open(apiErrorMessage(err, 'Não foi possível abrir o processo.'), 'Fechar', { duration: 5000 });
        this.cdr.markForCheck();
      }
    });
  }

  loadTickets(more = false): void {
    if (!more) this.tickets = emptySection();
    this.fill(this.tickets, this.center.tickets(this.id, PAGE, this.tickets.items.length), 'os chamados');
  }

  loadMovements(more = false): void {
    if (!more) this.movements = emptySection();
    this.fill(this.movements, this.center.movements(this.id, PAGE, this.movements.items.length), 'as movimentações');
  }

  private fill<T>(section: Section<T>, request: Observable<Page<T>>, what: string): void {
    // cada resposta escreve na seção que a pediu; ao trocar de ficha a seção antiga já foi descartada
    section.error = null;
    request.subscribe({
      next: (page) => {
        section.items = [...section.items, ...page.items];
        section.total = page.total;
        section.loading = false;
        this.cdr.markForCheck();
      },
      error: (err: unknown) => {
        section.error = apiErrorMessage(err, `Não foi possível carregar ${what}.`);
        section.loading = false;
        this.cdr.markForCheck();
      }
    });
  }

  can(permission: string): boolean {
    return this.auth.hasPermission(permission);
  }

  get status(): string {
    return this.record ? employeeStatus(this.record.employee) : '';
  }

  get statusLabel(): string {
    return EMPLOYEE_STATUS_LABELS[this.status] ?? this.status;
  }

  get employmentType(): string {
    const type = this.record?.employee.employment_type;
    return type ? (EMPLOYMENT_TYPE_LABELS[type] ?? type) : '';
  }

  /** Desligado ainda com equipamento: é o que a TI precisa recolher. */
  get pendingReturn(): number {
    return this.status === 'DESLIGADO' ? (this.record?.assets_in_custody ?? 0) : 0;
  }

  /** Em manutenção, o equipamento só sai pela tela do ativo (liberação ou baixa). */
  get returnable(): Custody[] {
    return this.assets?.current.filter((a) => a.status === 'IN_USE') ?? [];
  }

  deliver(): void {
    this.moveAssets(DeliverAssetsDialogComponent, {}, 'Entrega registrada');
  }

  registerReturn(): void {
    this.moveAssets(ReturnAssetsDialogComponent, { assets: this.returnable }, 'Devolução registrada');
  }

  private moveAssets(dialog: ComponentType<unknown>, data: object, done: string): void {
    if (!this.record) return;
    const { id, name } = this.record.employee;
    this.dialog
      .open(dialog, { width: '640px', maxWidth: '95vw', data: { employeeId: id, employeeName: name, ...data } })
      .afterClosed()
      .subscribe((saved) => {
        if (!saved) return;
        this.snackBar.open(done, 'Fechar', { duration: 3000 });
        this.load();
      });
  }

  edit(): void {
    if (!this.record) return;
    this.dialog
      .open(EmployeeDialogComponent, { width: '680px', maxWidth: '95vw', data: this.record.employee })
      .afterClosed()
      .subscribe((changes) => {
        if (!changes) return;
        this.organization.updateEmployee(this.id, changes).subscribe({
          next: () => {
            this.snackBar.open('Colaborador atualizado com sucesso', 'Fechar', { duration: 3000 });
            this.load();
          },
          error: (err) =>
            this.snackBar.open(apiErrorMessage(err, 'Erro ao atualizar colaborador'), 'Fechar', { duration: 5000 })
        });
      });
  }
}
