import { Component, DestroyRef, OnInit, inject, ChangeDetectorRef } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { MatTableModule } from '@angular/material/table';
import { MatButtonModule } from '@angular/material/button';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatIconModule } from '@angular/material/icon';
import { MatInputModule } from '@angular/material/input';
import { MatSelectModule } from '@angular/material/select';
import { MatDialog, MatDialogModule } from '@angular/material/dialog';
import { MatSnackBar, MatSnackBarModule } from '@angular/material/snack-bar';
import { Subject, Subscription, debounceTime } from 'rxjs';
import { AuthService } from '../../../core/auth/auth.service';
import { apiErrorMessage } from '../../../core/http/api-error';
import { LoadStateComponent } from '../../../shared/components/load-state/load-state.component';
import { EmployeeCenterService } from '../../../core/services/employee-center.service';
import {
  EMPLOYEE_STATUS_LABELS,
  Employee,
  OrganizationService,
  Sector,
  Unit,
  employeeStatus
} from '../../../core/services/organization.service';
import { EmployeeDialogComponent } from './employee-dialog.component';

@Component({
  selector: 'app-employee-list',
  standalone: true,
  imports: [
    FormsModule, RouterLink, MatTableModule, MatButtonModule, MatFormFieldModule, MatIconModule, MatInputModule,
    MatSelectModule, MatDialogModule, MatSnackBarModule, LoadStateComponent
  ],
  templateUrl: './employee-list.component.html',
  styleUrls: ['./employee-list.component.scss']
})
export class EmployeeList implements OnInit {
  private orgService = inject(OrganizationService);
  private centerService = inject(EmployeeCenterService);
  private auth = inject(AuthService);
  private dialog = inject(MatDialog);
  private snackBar = inject(MatSnackBar);
  private cdr = inject(ChangeDetectorRef);
  private destroyRef = inject(DestroyRef);

  displayedColumns: string[] = ['name', 'registration', 'job_title', 'sector', 'contact', 'status', 'actions'];
  dataSource: Employee[] = [];
  total = 0;
  pageIndex = 0;
  readonly pageSize = 25;

  filters = { q: '', status: '', unit_id: '', sector_id: '' };
  units: Unit[] = [];
  sectors: Sector[] = [];
  readonly statuses = Object.entries(EMPLOYEE_STATUS_LABELS);

  /** Primeira carga em andamento / falha (uma recarga que falha mantém a tabela e só avisa). */
  isLoading = true;
  loadError: string | null = null;
  private loaded = false;
  private typing = new Subject<void>();
  private request?: Subscription;

  ngOnInit(): void {
    this.typing.pipe(debounceTime(300), takeUntilDestroyed(this.destroyRef)).subscribe(() => this.applyFilters());
    this.destroyRef.onDestroy(() => this.request?.unsubscribe());
    this.loadData();
    // Sem permissão para ver unidades ou setores, o filtro correspondente apenas não aparece.
    if (this.can('organization.units.read')) {
      this.orgService.getUnits().subscribe({ next: (units) => this.setOptions(() => (this.units = units)), error: () => {} });
    }
    if (this.can('organization.sectors.read')) {
      this.orgService.getSectors().subscribe({ next: (rows) => this.setOptions(() => (this.sectors = rows)), error: () => {} });
    }
  }

  private setOptions(apply: () => void): void {
    apply();
    this.cdr.markForCheck();
  }

  can(permission: string): boolean {
    return this.auth.hasPermission(permission);
  }

  status(employee: Employee): string {
    return employeeStatus(employee);
  }

  statusLabel(employee: Employee): string {
    return EMPLOYEE_STATUS_LABELS[employeeStatus(employee)] ?? employee.status ?? '';
  }

  get searchPlaceholder(): string {
    return this.can('assets.read') ? 'Nome, matrícula, e-mail, ramal, patrimônio ou série' : 'Nome, matrícula, cargo, e-mail ou ramal';
  }

  get visibleSectors(): Sector[] {
    return this.filters.unit_id ? this.sectors.filter((s) => s.unit_id === this.filters.unit_id) : this.sectors;
  }

  get hasFilters(): boolean {
    return Object.values(this.filters).some((value) => !!value.trim());
  }

  onSearch(): void {
    this.typing.next();
  }

  onUnitChange(): void {
    this.filters.sector_id = '';
    this.applyFilters();
  }

  applyFilters(): void {
    this.pageIndex = 0;
    this.loadData();
  }

  goTo(page: number): void {
    this.pageIndex = page;
    this.loadData();
  }

  loadData() {
    if (!this.loaded) {
      this.isLoading = true;
      this.loadError = null;
    }
    this.request?.unsubscribe(); // a resposta de uma busca antiga não pode sobrescrever a nova
    this.request = this.centerService.search(this.filters, this.pageSize, this.pageIndex * this.pageSize).subscribe({
      next: ({ items, total }) => {
        if (!items.length && total > 0 && this.pageIndex > 0) {
          this.goTo(Math.ceil(total / this.pageSize) - 1); // a página deixou de existir
          return;
        }
        this.dataSource = items;
        this.total = total;
        this.loaded = true;
        this.isLoading = false;
        this.loadError = null;
        this.cdr.markForCheck();
      },
      error: (err) => {
        const msg = apiErrorMessage(err, 'Erro ao carregar colaboradores.');
        if (this.loaded) {
          this.snackBar.open(msg, 'Fechar', { duration: 4000 });
        } else {
          this.isLoading = false;
          this.loadError = msg;
        }
        this.cdr.markForCheck();
      }
    });
  }

  openDialog(employee?: Employee) {
    const dialogRef = this.dialog.open(EmployeeDialogComponent, {
      width: '680px',
      maxWidth: '95vw',
      data: employee || null
    });

    dialogRef.afterClosed().subscribe(result => {
      if (result) {
        if (employee) {
          this.orgService.updateEmployee(employee.id, result).subscribe({
            next: () => {
              this.snackBar.open('Colaborador atualizado com sucesso', 'Fechar', { duration: 3000 });
              this.loadData();
            },
            error: (err) => {
              this.snackBar.open(apiErrorMessage(err, 'Erro ao atualizar colaborador'), 'Fechar', { duration: 4000 });
            }
          });
        } else {
          this.orgService.createEmployee(result).subscribe({
            next: () => {
              this.snackBar.open('Colaborador criado com sucesso', 'Fechar', { duration: 3000 });
              this.loadData();
            },
            error: (err) => {
              this.snackBar.open(apiErrorMessage(err, 'Erro ao criar colaborador'), 'Fechar', { duration: 4000 });
            }
          });
        }
      }
    });
  }

  deleteEmployee(id: string) {
    if (confirm(
      'Desligar este colaborador? Se ele tiver conta de acesso, ela será encerrada e as sessões abertas cairão. '
      + 'O histórico é mantido. Reativar o cadastro depois não reativa a conta.'
    )) {
      this.orgService.deleteEmployee(id).subscribe({
        next: () => {
          this.snackBar.open('Colaborador desligado com sucesso', 'Fechar', { duration: 3000 });
          this.loadData();
        },
        error: (err) => {
          this.snackBar.open(apiErrorMessage(err, 'Erro ao desligar colaborador'), 'Fechar', { duration: 4000 });
        }
      });
    }
  }
}
