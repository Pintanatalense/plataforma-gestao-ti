import { ChangeDetectorRef, Component, inject } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import { MAT_DIALOG_DATA, MatDialogModule, MatDialogRef } from '@angular/material/dialog';
import { apiErrorMessage } from '../../../core/http/api-error';
import { CONDITION_LABELS } from '../../../core/i18n/asset-labels';
import { AssetService } from '../../../core/services/asset.service';

export interface ReturnAssetsData {
  employeeId: string;
  employeeName: string;
  assets: { asset_id: string; tag: string; name: string }[];
}

/** Devolução de um ou mais equipamentos da mesma pessoa. Fecha com `true` quando gravou. */
@Component({
  selector: 'app-return-assets-dialog',
  standalone: true,
  imports: [FormsModule, MatButtonModule, MatDialogModule],
  styleUrls: ['./asset-batch.scss'],
  template: `
    <h2 mat-dialog-title>Devolução de {{ data.employeeName }}</h2>
    <mat-dialog-content>
      <p class="hint">Marque o que foi entregue à TI. Os equipamentos ficam aguardando inspeção antes de voltar ao estoque.</p>
      @for (row of rows; track row.asset.asset_id) {
        <div class="line" data-testid="return-row">
          <label class="pick"><input type="checkbox" [(ngModel)]="row.selected"> <strong>{{ row.asset.tag }}</strong> {{ row.asset.name }}</label>
          @if (row.selected) {
            <select [(ngModel)]="row.condition" [attr.aria-label]="'Condição de ' + row.asset.tag">
              @for (c of conditions; track c[0]) { <option [value]="c[0]">{{ c[1] }}</option> }
            </select>
            <input type="text" [(ngModel)]="row.notes" [attr.aria-label]="'Observação de ' + row.asset.tag"
                   [placeholder]="row.condition === 'GOOD' ? 'Observação (opcional)' : 'Descreva o dano ou o que falta'">
          }
        </div>
      }
      @if (error) { <p class="error" role="alert" data-testid="batch-error">{{ error }}</p> }
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close>Cancelar</button>
      <button mat-flat-button color="primary" [disabled]="saving || !valid" (click)="save()" data-testid="batch-save">
        Registrar devolução ({{ selected.length }})
      </button>
    </mat-dialog-actions>
  `
})
export class ReturnAssetsDialogComponent {
  readonly data = inject<ReturnAssetsData>(MAT_DIALOG_DATA);
  private ref = inject(MatDialogRef<ReturnAssetsDialogComponent>);
  private assets = inject(AssetService);
  private cdr = inject(ChangeDetectorRef);

  readonly conditions = Object.entries(CONDITION_LABELS);
  rows = this.data.assets.map((asset) => ({ asset, selected: false, condition: 'GOOD', notes: '' }));
  saving = false;
  error = '';

  get selected() {
    return this.rows.filter((r) => r.selected);
  }

  get valid(): boolean {
    return this.selected.length > 0 && this.selected.every((r) => r.condition === 'GOOD' || !!r.notes.trim());
  }

  save(): void {
    this.saving = true;
    this.error = '';
    const items = this.selected.map((r) => ({
      asset_id: r.asset.asset_id, condition: r.condition, notes: r.notes.trim() || undefined
    }));
    this.assets.returnBatch({ employee_id: this.data.employeeId, items }).subscribe({
      next: () => this.ref.close(true),
      error: (err) => {
        this.saving = false;
        this.error = `${apiErrorMessage(err, 'Não foi possível registrar.')} Nada foi gravado.`;
        this.cdr.markForCheck();
      }
    });
  }
}
