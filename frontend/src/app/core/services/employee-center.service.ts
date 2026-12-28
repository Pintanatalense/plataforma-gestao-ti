import { Injectable, inject } from '@angular/core';
import { HttpClient, HttpParams } from '@angular/common/http';
import { Observable, map } from 'rxjs';
import { Employee } from './organization.service';

export interface PersonRef {
  id: string;
  name: string;
  registration_number: string;
}

export interface EmployeeRecord {
  employee: Employee;
  manager: PersonRef | null;
  subordinates_count: number;
  account: { id: string; email: string; is_active: boolean } | null;
  sections: { account: boolean; assets: boolean };
  assets_in_custody: number | null;
  assets_reserved: number | null;
}

export interface Custody {
  asset_id: string;
  tag: string;
  name: string;
  serial_number: string | null;
  category: string | null;
  status: string;
  received_at: string | null;
  received_ticket_id: string | null;
  returned_at: string | null;
  returned_ticket_id: string | null;
  ended_by: string | null;
  condition?: string | null;
}

export interface EmployeeAssets {
  current: Custody[];
  reserved: Custody[];
  returned: Custody[];
}

export interface EmployeeMovement {
  id: string;
  created_at: string;
  movement_type: string;
  direction: 'received' | 'released' | 'other';
  asset_id: string;
  asset_tag: string;
  asset_name: string;
  from_employee: string | null;
  to_employee: string | null;
  status_from: string | null;
  status_to: string | null;
  ticket_id: string | null;
  notes: string | null;
  condition?: string | null;
  author: string | null;
}

export interface EmployeeTicket {
  id: string;
  title: string;
  status: string;
  priority: string;
  category: string | null;
  created_at: string;
  relation: 'requester' | 'equipment';
}

export interface EmployeeFilters {
  q?: string;
  status?: string;
  unit_id?: string;
  sector_id?: string;
}

export interface Page<T> {
  items: T[];
  total: number;
}

/** Central do Colaborador: busca paginada e ficha individual (só leitura). */
@Injectable({ providedIn: 'root' })
export class EmployeeCenterService {
  private http = inject(HttpClient);
  private baseUrl = '/api/v1/organization/employees';

  search(filters: EmployeeFilters, limit: number, offset: number): Observable<Page<Employee>> {
    let params = new HttpParams().set('limit', limit).set('offset', offset);
    for (const [key, value] of Object.entries(filters)) {
      if (value?.trim()) params = params.set(key, value.trim());
    }
    return this.page<Employee>(this.baseUrl, params);
  }

  record(id: string): Observable<EmployeeRecord> {
    return this.http.get<EmployeeRecord>(`${this.baseUrl}/${id}/record`);
  }

  assets(id: string): Observable<EmployeeAssets> {
    return this.http.get<EmployeeAssets>(`${this.baseUrl}/${id}/assets`);
  }

  movements(id: string, limit: number, offset: number): Observable<Page<EmployeeMovement>> {
    return this.page(`${this.baseUrl}/${id}/movements`, new HttpParams().set('limit', limit).set('offset', offset));
  }

  tickets(id: string, limit: number, offset: number): Observable<Page<EmployeeTicket>> {
    return this.page(`${this.baseUrl}/${id}/tickets`, new HttpParams().set('limit', limit).set('offset', offset));
  }

  private page<T>(url: string, params: HttpParams): Observable<Page<T>> {
    return this.http.get<T[]>(url, { params, observe: 'response' }).pipe(
      map((res) => ({
        items: res.body ?? [],
        total: Number(res.headers.get('X-Total-Count') ?? res.body?.length ?? 0)
      }))
    );
  }
}
