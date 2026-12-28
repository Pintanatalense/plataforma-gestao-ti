import { DatePipe } from '@angular/common';
import { ChangeDetectorRef, Component, OnInit, inject } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { MatButtonModule } from '@angular/material/button';
import { Subscription } from 'rxjs';
import { apiErrorMessage } from '../../../core/http/api-error';
import {
  OffboardingService,
  OffboardingSummary,
  PROCESS_STATUS_LABELS,
  pendingLabels
} from '../../../core/services/offboarding.service';
import { LoadStateComponent } from '../../../shared/components/load-state/load-state.component';

const PAGE = 50;

@Component({
  selector: 'app-offboarding-list',
  standalone: true,
  imports: [DatePipe, FormsModule, RouterLink, MatButtonModule, LoadStateComponent],
  styleUrls: ['./offboarding.scss'],
  template: `
    <div class="page-container">
      <div class="row">
        <div>
          <h1>Desligamentos</h1>
          <p class="subtitle">Informação confidencial. Para abrir um processo, use o botão na ficha do colaborador.</p>
        </div>
        <span class="spacer"></span>
        <label>Situação
          <select [(ngModel)]="status" (ngModelChange)="load()" data-testid="filter-status">
            <option value="OPEN">Em andamento</option>
            <option value="COMPLETED">Concluídos</option>
            <option value="CANCELED">Cancelados</option>
            <option value="">Todos</option>
          </select>
        </label>
      </div>
      <app-load-state [loading]="loading" [error]="error" [empty]="!items.length"
                      emptyText="Nenhum processo nesta situação." (retry)="load()">
        <div class="table-container card">
          <table data-testid="offboardings">
            <thead><tr><th>Colaborador</th><th>Situação</th><th>Data prevista</th><th>Responsável</th><th>Tarefas</th><th>Falta</th></tr></thead>
            <tbody>
              @for (p of items; track p.id) {
                <tr>
                  <td><a [routerLink]="['/offboardings', p.id]">{{ p.employee.name }}</a> <span class="muted">({{ p.employee.registration_number }})</span></td>
                  <td>{{ labels[p.status] }}</td>
                  <td>{{ (p.planned_date | date: 'dd/MM/yyyy') || '—' }}</td>
                  <td>{{ p.responsible?.name || '—' }}</td>
                  <td>{{ p.tasks_done }} de {{ p.tasks_total }}</td>
                  <td>{{ p.pending ? (missing(p) || 'nada: pronto para concluir') : '—' }}</td>
                </tr>
              }
            </tbody>
          </table>
        </div>
        @if (items.length < total) {
          <button mat-button (click)="load(true)">Mostrar mais ({{ total - items.length }})</button>
        }
      </app-load-state>
    </div>
  `
})
export class OffboardingListComponent implements OnInit {
  private service = inject(OffboardingService);
  private cdr = inject(ChangeDetectorRef);
  private request?: Subscription;

  readonly labels = PROCESS_STATUS_LABELS;
  status = 'OPEN';
  items: OffboardingSummary[] = [];
  total = 0;
  loading = true;
  error: string | null = null;

  ngOnInit(): void {
    this.load();
  }

  missing(process: OffboardingSummary): string {
    return pendingLabels(process.pending).join(', ');
  }

  load(more = false): void {
    if (!more) {
      this.items = [];
      this.loading = true;
    }
    this.error = null;
    this.request?.unsubscribe();
    this.request = this.service.list({ status: this.status }, PAGE, this.items.length).subscribe({
      next: (page) => {
        this.items = [...this.items, ...page.items];
        this.total = page.total;
        this.loading = false;
        this.cdr.markForCheck();
      },
      error: (err) => {
        this.error = apiErrorMessage(err, 'Não foi possível carregar os desligamentos.');
        this.loading = false;
        this.cdr.markForCheck();
      }
    });
  }
}
