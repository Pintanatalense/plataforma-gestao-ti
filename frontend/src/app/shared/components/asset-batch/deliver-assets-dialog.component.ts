import { ChangeDetectorRef, Component, OnInit, inject } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import { MAT_DIALOG_DATA, MatDialogModule, MatDialogRef } from '@angular/material/dialog';
import { apiErrorMessage } from '../../../core/http/api-error';
import { Asset, AssetService } from '../../../core/services/asset.service';
import { LoadStateComponent } from '../load-state/load-state.component';

export interface DeliverAssetsData {
  employeeId: string;
  employeeName: string;
}

const MAX_VISIBLE = 50;

/** Entrega de um ou mais equipamentos disponíveis (ou reservados para a pessoa). Fecha com `true` quando gravou. */
@Component({
  selector: 'app-deliver-assets-dialog',
  standalone: true,
  imports: [FormsModule, MatButtonModule, MatDialogModule, LoadStateComponent],
  styleUrls: ['./asset-batch.scss'],
  template: `
    <h2 mat-dialog-title>Entregar a {{ data.employeeName }}</h2>
    <mat-dialog-content>
      <app-load-state [loading]="loading" [error]="loadError" [empty]="!available.length"
                      emptyText="Nenhum equipamento em estoque ou reservado para esta pessoa." (retry)="load()">
        <input class="search" type="search" [(ngModel)]="query" placeholder="Patrimônio, nome ou série"
               aria-label="Buscar equipamento" data-testid="batch-search">
        @for (a of visible; track a.id) {
          <label class="line pick" data-testid="deliver-row">
            <input type="checkbox" [checked]="picked.has(a.id)" (change)="toggle(a.id)">
            <strong>{{ a.tag }}</strong> {{ a.name }}
            @if (a.status === 'RESERVED') { <span class="hint">reservado para esta pessoa</span> }
          </label>
        } @empty { <p class="hint">Nada encontrado com essa busca.</p> }
        @if (matches.length > visible.length) {
          <p class="hint">Mostrando {{ visible.length }} de {{ matches.length }}. Refine a busca.</p>
        }
        <input class="search" type="text" [(ngModel)]="notes" placeholder="Observação (opcional)" aria-label="Observação">
      </app-load-state>
      @if (error) { <p class="error" role="alert" data-testid="batch-error">{{ error }}</p> }
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close>Cancelar</button>
      <button mat-flat-button color="primary" [disabled]="saving || !picked.size || picked.size > 50" (click)="save()"
              data-testid="batch-save">Entregar ({{ picked.size }})</button>
    </mat-dialog-actions>
  `
})
export class DeliverAssetsDialogComponent implements OnInit {
  readonly data = inject<DeliverAssetsData>(MAT_DIALOG_DATA);
  private ref = inject(MatDialogRef<DeliverAssetsDialogComponent>);
  private assets = inject(AssetService);
  private cdr = inject(ChangeDetectorRef);

  available: Asset[] = [];
  picked = new Set<string>();
  query = '';
  notes = '';
  loading = true;
  loadError: string | null = null;
  saving = false;
  error = '';

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.loading = true;
    this.loadError = null;
    this.assets.getAssets().subscribe({
      next: (assets) => {
        this.available = assets.filter(
          (a) => (a.status === 'IN_STOCK' && !a.employee_id) || (a.status === 'RESERVED' && a.employee_id === this.data.employeeId)
        );
        this.loading = false;
        this.cdr.markForCheck();
      },
      error: (err) => {
        this.loadError = apiErrorMessage(err, 'Não foi possível carregar os equipamentos.');
        this.loading = false;
        this.cdr.markForCheck();
      }
    });
  }

  get matches(): Asset[] {
    const q = this.query.trim().toLowerCase();
    return q ? this.available.filter((a) => `${a.tag} ${a.name} ${a.serial_number ?? ''}`.toLowerCase().includes(q)) : this.available;
  }

  /** Os já marcados continuam visíveis mesmo fora da busca: ninguém entrega o que não está vendo. */
  get visible(): Asset[] {
    const matches = this.matches.slice(0, MAX_VISIBLE);
    return [...this.available.filter((a) => this.picked.has(a.id) && !matches.includes(a)), ...matches];
  }

  toggle(id: string): void {
    if (!this.picked.delete(id)) this.picked.add(id);
  }

  save(): void {
    this.saving = true;
    this.error = '';
    this.assets
      .deliverBatch({ employee_id: this.data.employeeId, asset_ids: [...this.picked], notes: this.notes.trim() || undefined })
      .subscribe({
        next: () => this.ref.close(true),
        error: (err) => {
          this.saving = false;
          this.error = `${apiErrorMessage(err, 'Não foi possível registrar.')} Nada foi gravado.`;
          this.cdr.markForCheck();
        }
      });
  }
}
