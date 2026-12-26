import { DatePipe } from '@angular/common';
import { ChangeDetectorRef, Component, OnInit, inject, viewChildren } from '@angular/core';
import { FormsModule, NgModel } from '@angular/forms';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { MatButtonModule } from '@angular/material/button';
import { MatDialog, MatDialogModule } from '@angular/material/dialog';
import { MatIconModule } from '@angular/material/icon';
import { MatSnackBar, MatSnackBarModule } from '@angular/material/snack-bar';
import { Observable } from 'rxjs';
import { AuthService } from '../../../core/auth/auth.service';
import { apiErrorMessage } from '../../../core/http/api-error';
import { ASSET_STATUS_LABELS } from '../../../core/i18n/asset-labels';
import {
  OffboardingHistoryEntry,
  OffboardingProcess,
  OffboardingService,
  OffboardingTask,
  PROCESS_STATUS_LABELS,
  TASK_STATUS_LABELS,
  TaskChanges,
  TaskStatus,
  UserRef,
  pendingLabels
} from '../../../core/services/offboarding.service';
import { ReturnAssetsDialogComponent } from '../../../shared/components/asset-batch/return-assets-dialog.component';
import { LoadStateComponent } from '../../../shared/components/load-state/load-state.component';

const EVENT_LABELS: Record<string, string> = {
  'offboarding.opened': 'Processo aberto',
  'offboarding.updated': 'Data ou responsável do processo alterado',
  'offboarding.task_added': 'Tarefa incluída',
  'offboarding.task_updated': 'Tarefa alterada',
  'offboarding.task_status': 'Situação da tarefa',
  'offboarding.executed': 'Colaborador desligado e acesso encerrado',
  'offboarding.completed': 'Processo concluído',
  'offboarding.canceled': 'Processo cancelado'
};

@Component({
  selector: 'app-offboarding-detail',
  standalone: true,
  imports: [DatePipe, FormsModule, RouterLink, MatButtonModule, MatDialogModule, MatIconModule, MatSnackBarModule, LoadStateComponent],
  styleUrls: ['./offboarding.scss'],
  templateUrl: './offboarding-detail.component.html'
})
export class OffboardingDetailComponent implements OnInit {
  private service = inject(OffboardingService);
  private auth = inject(AuthService);
  private dialog = inject(MatDialog);
  private snackBar = inject(MatSnackBar);
  private cdr = inject(ChangeDetectorRef);
  private id = inject(ActivatedRoute).snapshot.paramMap.get('id') ?? '';

  private fields = viewChildren(NgModel);

  process: OffboardingProcess | null = null;
  history: OffboardingHistoryEntry[] = [];
  historyError: string | null = null;
  people: UserRef[] = [];
  loading = true;
  error: string | null = null;
  saving = false;
  canceling = false;
  cancelReason = '';
  newTask = { title: '', is_required: true };

  readonly processLabels = PROCESS_STATUS_LABELS;
  readonly taskLabels = TASK_STATUS_LABELS;
  readonly eventLabels = EVENT_LABELS;
  readonly assetStatus = ASSET_STATUS_LABELS;
  readonly today = new Date().toLocaleDateString('en-CA'); // aaaa-mm-dd no fuso local

  ngOnInit(): void {
    this.load();
    this.service.responsibles().subscribe({
      next: (people) => {
        this.people = people;
        this.cdr.markForCheck();
      },
      error: (err) => this.warn(err, 'Não foi possível carregar os responsáveis.')
    });
  }

  load(): void {
    this.loading = true;
    this.error = null;
    this.service.get(this.id).subscribe({
      next: (process) => this.show(process),
      error: (err) => {
        this.loading = false;
        this.error = apiErrorMessage(err, 'Não foi possível abrir o processo.');
        this.cdr.markForCheck();
      }
    });
  }

  get isOpen(): boolean {
    return this.process?.status === 'OPEN';
  }

  get missing(): string[] {
    return pendingLabels(this.process?.pending ?? null);
  }

  get canExecute(): boolean {
    const pending = this.process?.pending;
    return !!pending && (pending.employee_active || pending.account_open)
      && this.can('organization.employees.update')
      && (!this.process?.has_account || this.can('identity.users.update'));
  }

  can(permission: string): boolean {
    return this.auth.hasPermission(permission);
  }

  isLate(task: OffboardingTask): boolean {
    return this.isOpen && task.status === 'PENDING' && !!task.due_date && task.due_date < this.today;
  }

  /** Opções do seletor: quem pode ser responsável hoje e, se já não puder, quem está gravado. */
  options(current: UserRef | null): UserRef[] {
    return current && !this.people.some((p) => p.id === current.id) ? [current, ...this.people] : this.people;
  }

  setProcess(changes: { planned_date?: string | null; responsible_id?: string | null }): void {
    this.run(this.service.update(this.id, changes), 'Processo atualizado');
  }

  setTask(task: OffboardingTask, changes: TaskChanges): void {
    this.run(this.service.updateTask(this.id, task.id, changes), 'Tarefa atualizada');
  }

  setStatus(task: OffboardingTask, status: TaskStatus, note: string): void {
    if (status === 'NOT_APPLICABLE' && !note.trim()) {
      this.snackBar.open('Escreva na observação por que a tarefa não se aplica.', 'Fechar', { duration: 5000 });
      this.refresh();
      return;
    }
    this.setTask(task, { status, note });
  }

  get returnable() {
    return this.process?.assets_pending.filter((a) => a.status === 'IN_USE') ?? [];
  }

  registerReturn(): void {
    const employee = this.process?.employee;
    if (!employee) return;
    this.dialog
      .open(ReturnAssetsDialogComponent, {
        width: '640px', maxWidth: '95vw',
        data: { employeeId: employee.id, employeeName: employee.name, assets: this.returnable }
      })
      .afterClosed()
      .subscribe((saved) => {
        if (saved) this.refresh();
      });
  }

  addTask(): void {
    const title = this.newTask.title.trim();
    if (!title) return;
    this.run(this.service.addTask(this.id, { ...this.newTask, title }), 'Tarefa incluída', () => {
      this.newTask = { title: '', is_required: true };
    });
  }

  execute(): void {
    if (confirm(
      `Desligar ${this.process?.employee.name} agora? A conta de acesso, se houver, será encerrada e as sessões abertas `
      + 'cairão. Cancelar o processo depois não desfaz isso.'
    )) {
      this.run(this.service.execute(this.id), 'Colaborador desligado');
    }
  }

  complete(): void {
    this.run(this.service.complete(this.id), 'Processo concluído');
  }

  cancel(): void {
    const reason = this.cancelReason.trim();
    if (reason.length < 3) return;
    this.run(this.service.cancel(this.id, reason), 'Processo cancelado', () => (this.canceling = false));
  }

  private run(request: Observable<OffboardingProcess>, done: string, after?: () => void): void {
    if (this.saving) return;
    this.saving = true;
    request.subscribe({
      next: (process) => {
        this.saving = false;
        after?.();
        this.show(process);
        this.snackBar.open(done, 'Fechar', { duration: 2500 });
      },
      error: (err) => {
        this.saving = false;
        this.warn(err, 'Não foi possível salvar.');
        this.refresh(); // a tela volta a mostrar o que está gravado
      }
    });
  }

  private refresh(): void {
    this.service.get(this.id).subscribe({
      next: (process) => {
        this.show(process);
        this.revertFields();
      },
      error: () => this.revertFields()
    });
  }

  /** O valor recusado continuaria no campo: para o Angular, o dado de origem não mudou. */
  private revertFields(): void {
    this.cdr.detectChanges();
    for (const field of this.fields()) {
      if (field.control.value === field.model) continue;
      field.viewModel = field.model;
      field.control.setValue(field.model, { emitViewToModelChange: false });
    }
  }

  private show(process: OffboardingProcess): void {
    this.process = process;
    this.loading = false;
    this.cdr.markForCheck();
    this.service.history(this.id).subscribe({
      next: (history) => {
        this.history = history;
        this.historyError = null;
        this.cdr.markForCheck();
      },
      error: (err) => {
        this.historyError = apiErrorMessage(err, 'Não foi possível carregar o histórico.');
        this.cdr.markForCheck();
      }
    });
  }

  private warn(err: unknown, fallback: string): void {
    this.snackBar.open(apiErrorMessage(err, fallback), 'Fechar', { duration: 6000 });
    this.cdr.markForCheck();
  }
}
