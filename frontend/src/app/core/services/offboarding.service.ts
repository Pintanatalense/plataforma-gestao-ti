import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable, map } from 'rxjs';
import { Custody, Page, PersonRef } from './employee-center.service';

export type ProcessStatus = 'OPEN' | 'COMPLETED' | 'CANCELED';
export type TaskStatus = 'PENDING' | 'DONE' | 'NOT_APPLICABLE';

export interface UserRef {
  id: string;
  name: string;
}

export interface OffboardingTask {
  id: string;
  title: string;
  is_required: boolean;
  status: TaskStatus;
  responsible: UserRef | null;
  due_date: string | null;
  note: string | null;
  completed_by: UserRef | null;
  completed_at: string | null;
}

export interface OffboardingPending {
  employee_active: boolean;
  account_open: boolean;
  assets: number;
  tasks: number;
}

export interface OffboardingSummary {
  id: string;
  status: ProcessStatus;
  employee: PersonRef;
  planned_date: string | null;
  responsible: UserRef | null;
  created_at: string;
  closed_at: string | null;
  tasks_total: number;
  tasks_done: number;
  pending: OffboardingPending | null;
}

export interface OffboardingProcess extends OffboardingSummary {
  opened_by: UserRef | null;
  closed_by: UserRef | null;
  cancel_reason: string | null;
  has_account: boolean;
  tasks: OffboardingTask[];
  assets_pending: Custody[];
  assets_returned: Custody[];
}

export interface OffboardingHistoryEntry {
  id: string;
  event_type: string;
  created_at: string;
  author: string | null;
  task: string | null;
  status: string | null;
}

export interface TaskChanges {
  status?: TaskStatus;
  responsible_id?: string | null;
  due_date?: string | null;
  note?: string | null;
}

export const OFFBOARDING_PERMISSION = 'organization.offboarding.manage';

export const PROCESS_STATUS_LABELS: Record<ProcessStatus, string> = {
  OPEN: 'Em andamento',
  COMPLETED: 'Concluído',
  CANCELED: 'Cancelado'
};

export const TASK_STATUS_LABELS: Record<TaskStatus, string> = {
  PENDING: 'Pendente',
  DONE: 'Feita',
  NOT_APPLICABLE: 'Não se aplica'
};

/** O que falta para concluir, em frases curtas; lista vazia = nada pendente. */
export function pendingLabels(pending: OffboardingPending | null): string[] {
  if (!pending) return [];
  return [
    pending.employee_active ? 'colaborador ainda ativo' : '',
    pending.account_open ? 'conta de acesso aberta' : '',
    pending.assets ? `${pending.assets} equipamento(s) por devolver` : '',
    pending.tasks ? `${pending.tasks} tarefa(s) obrigatória(s)` : ''
  ].filter(Boolean);
}

/** Desligamento operacional (ADR-028, Entrega 3). Toda ação devolve o processo já atualizado. */
@Injectable({ providedIn: 'root' })
export class OffboardingService {
  private http = inject(HttpClient);
  private baseUrl = '/api/v1/offboardings';

  list(filters: { status?: string; employee_id?: string }, limit: number, offset: number): Observable<Page<OffboardingSummary>> {
    let params = new HttpParams().set('limit', limit).set('offset', offset);
    for (const [key, value] of Object.entries(filters)) {
      if (value) params = params.set(key, value);
    }
    return this.http.get<OffboardingSummary[]>(this.baseUrl, { params, observe: 'response' }).pipe(
      map((res) => ({
        items: res.body ?? [],
        total: Number(res.headers.get('X-Total-Count') ?? res.body?.length ?? 0)
      }))
    );
  }

  open(employeeId: string): Observable<OffboardingProcess> {
    return this.http.post<OffboardingProcess>(this.baseUrl, { employee_id: employeeId });
  }

  responsibles(): Observable<UserRef[]> {
    return this.http.get<UserRef[]>(`${this.baseUrl}/responsibles`);
  }

  get(id: string): Observable<OffboardingProcess> {
    return this.http.get<OffboardingProcess>(`${this.baseUrl}/${id}`);
  }

  history(id: string): Observable<OffboardingHistoryEntry[]> {
    return this.http.get<OffboardingHistoryEntry[]>(`${this.baseUrl}/${id}/history`);
  }

  update(id: string, changes: { planned_date?: string | null; responsible_id?: string | null }): Observable<OffboardingProcess> {
    return this.http.patch<OffboardingProcess>(`${this.baseUrl}/${id}`, changes);
  }

  addTask(id: string, task: { title: string; is_required: boolean }): Observable<OffboardingProcess> {
    return this.http.post<OffboardingProcess>(`${this.baseUrl}/${id}/tasks`, task);
  }

  updateTask(id: string, taskId: string, changes: TaskChanges): Observable<OffboardingProcess> {
    return this.http.patch<OffboardingProcess>(`${this.baseUrl}/${id}/tasks/${taskId}`, changes);
  }

  execute(id: string): Observable<OffboardingProcess> {
    return this.http.post<OffboardingProcess>(`${this.baseUrl}/${id}/execute`, {});
  }

  complete(id: string): Observable<OffboardingProcess> {
    return this.http.post<OffboardingProcess>(`${this.baseUrl}/${id}/complete`, {});
  }

  cancel(id: string, reason: string): Observable<OffboardingProcess> {
    return this.http.post<OffboardingProcess>(`${this.baseUrl}/${id}/cancel`, { reason });
  }
}
