import { Routes } from '@angular/router';
import { LoginComponent } from './features/auth/login/login.component';
import { ShellComponent } from './core/layout/shell/shell.component';
import { setupGuard } from './core/auth/setup.guard';
import { anyPermissionGuard, authGuard, guestGuard, permissionGuard } from './core/auth/auth.guard';

export const routes: Routes = [
  {
    path: 'setup',
    loadComponent: () => import('./features/setup/setup.component').then(m => m.SetupComponent),
    canActivate: [setupGuard]
  },
  {
    path: 'login',
    component: LoginComponent,
    canActivate: [guestGuard]
  },
  {
    path: 'forgot-password',
    loadComponent: () => import('./features/auth/forgot-password/forgot-password.component').then(m => m.ForgotPasswordComponent),
    canActivate: [guestGuard]
  },
  {
    path: 'reset-password',
    loadComponent: () => import('./features/auth/reset-password/reset-password.component').then(m => m.ResetPasswordComponent)
  },
  {
    path: 'change-password',
    loadComponent: () => import('./features/auth/change-password/change-password.component').then(m => m.ChangePasswordComponent),
    canActivate: [authGuard]
  },
  {
    path: '',
    component: ShellComponent,
    canActivate: [authGuard],
    children: [
      {
        path: '',
        redirectTo: 'dashboard',
        pathMatch: 'full'
      },
      {
        path: 'dashboard',
        loadComponent: () => import('./features/dashboard/dashboard.component').then(m => m.Dashboard)
      },
      {
        path: 'organization',
        canActivate: [permissionGuard('organization.units.read')],
        loadComponent: () => import('./features/organization/unit-list/unit-list.component').then(m => m.UnitList)
      },
      {
        path: 'organization/company',
        canActivate: [permissionGuard('organization.company.read')],
        loadComponent: () => import('./features/organization/company/company.component').then(m => m.CompanyComponent)
      },
      {
        path: 'organization/sectors',
        canActivate: [permissionGuard('organization.sectors.read')],
        loadComponent: () => import('./features/organization/sector-list/sector-list.component').then(m => m.SectorList)
      },
      {
        path: 'organization/employees',
        canActivate: [permissionGuard('organization.employees.read')],
        loadComponent: () => import('./features/organization/employee-list/employee-list.component').then(m => m.EmployeeList)
      },
      {
        path: 'organization/employees/:id',
        canActivate: [permissionGuard('organization.employees.read')],
        loadComponent: () => import('./features/organization/employee-detail/employee-detail.component').then(m => m.EmployeeDetailComponent)
      },
      {
        path: 'offboardings',
        canActivate: [permissionGuard('organization.offboarding.manage')],
        loadComponent: () => import('./features/organization/offboarding/offboarding-list.component').then(m => m.OffboardingListComponent)
      },
      {
        path: 'offboardings/:id',
        canActivate: [permissionGuard('organization.offboarding.manage')],
        loadComponent: () => import('./features/organization/offboarding/offboarding-detail.component').then(m => m.OffboardingDetailComponent)
      },
      {
        path: 'identity/users',
        canActivate: [permissionGuard('identity.users.read')],
        loadComponent: () => import('./features/identity/user-list/user-list.component').then(m => m.UserList)
      },
      {
        path: 'identity/roles',
        canActivate: [permissionGuard('identity.roles.read')],
        loadComponent: () => import('./features/identity/role-list/role-list.component').then(m => m.RoleList)
      },
      {
        path: 'audit',
        canActivate: [permissionGuard('audit.read')],
        loadComponent: () => import('./features/audit/audit.component').then(m => m.AuditComponent)
      },
      {
        path: 'admin',
        canActivate: [permissionGuard('identity.roles.read')],
        loadComponent: () => import('./features/admin/admin.component').then(m => m.AdminComponent)
      },
      {
        path: 'channels',
        canActivate: [anyPermissionGuard('notifications.manage', 'system.backup.manage')],
        loadComponent: () => import('./features/channels/channels-page.component').then(m => m.ChannelsPageComponent)
      },
      {
        path: 'notifications',
        loadComponent: () => import('./features/notifications/inbox/inbox.component').then(m => m.InboxComponent)
      },
      {
        path: 'notifications/preferences',
        loadComponent: () => import('./features/notifications/preferences/preferences.component').then(m => m.PreferencesComponent)
      },
      {
        path: 'notifications/messages',
        canActivate: [anyPermissionGuard('notifications.messages.send', 'notifications.messages.schedule', 'notifications.messages.read', 'notifications.manage')],
        loadComponent: () => import('./features/notifications/messages/messages-page.component').then(m => m.MessagesPageComponent)
      },
      {
        path: 'notifications/admin',
        canActivate: [permissionGuard('notifications.manage')],
        loadComponent: () => import('./features/notifications/admin/notifications-admin.component').then(m => m.NotificationsAdminComponent)
      },
      {
        path: 'service-desk',
        loadComponent: () => import('./features/service-desk/ticket-list/ticket-list.component').then(m => m.TicketListComponent)
      },
      {
        path: 'service-desk/categories',
        canActivate: [permissionGuard('service_desk.categories.manage')],
        loadComponent: () => import('./features/service-desk/category-list/category-list.component').then(m => m.CategoryListComponent)
      },
      {
        path: 'service-desk/reports',
        canActivate: [permissionGuard('service_desk.reports.read')],
        loadComponent: () => import('./features/service-desk/ticket-report/ticket-report.component').then(m => m.TicketReportComponent)
      },
      {
        path: 'service-desk/templates',
        canActivate: [permissionGuard('service_desk.templates.manage')],
        loadComponent: () => import('./features/service-desk/ticket-templates/ticket-templates.component').then(m => m.TicketTemplatesComponent)
      },
      {
        path: 'service-desk/sla',
        canActivate: [permissionGuard('service_desk.sla.manage')],
        loadComponent: () => import('./features/service-desk/sla-admin/sla-admin.component').then(m => m.SlaAdminComponent)
      },
      {
        path: 'service-desk/new',
        loadComponent: () => import('./features/service-desk/ticket-create/ticket-create.component').then(m => m.TicketCreateComponent)
      },
      {
        path: 'service-desk/:id',
        loadComponent: () => import('./features/service-desk/ticket-detail/ticket-detail.component').then(m => m.TicketDetailComponent)
      },
      {
        path: 'assets',
        canActivate: [permissionGuard('assets.read')],
        loadComponent: () => import('./features/assets/asset-list/asset-list.component').then(m => m.AssetListComponent)
      },
      {
        path: 'assets/categories',
        canActivate: [permissionGuard('assets.read')],
        loadComponent: () => import('./features/assets/category-list/category-list.component').then(m => m.AssetCategoryListComponent)
      },
      {
        path: 'assets/new',
        canActivate: [permissionGuard('assets.write')],
        loadComponent: () => import('./features/assets/asset-create/asset-create.component').then(m => m.AssetCreateComponent)
      },
      {
        path: 'assets/import-glpi',
        canActivate: [permissionGuard('assets.import')],
        loadComponent: () => import('./features/assets/asset-glpi-import/asset-glpi-import.component').then(m => m.AssetGlpiImportComponent)
      },
      {
        path: 'assets/statement-template',
        canActivate: [permissionGuard('organization.company.update')],
        loadComponent: () => import('./features/assets/statement-template/statement-template.component').then(m => m.StatementTemplateComponent)
      },
      {
        path: 'assets/:id',
        canActivate: [permissionGuard('assets.read')],
        loadComponent: () => import('./features/assets/asset-detail/asset-detail.component').then(m => m.AssetDetailComponent)
      },
      {
        path: 'stock',
        canActivate: [permissionGuard('stock.read')],
        loadComponent: () => import('./features/stock/stock-list/stock-list.component').then(m => m.StockListComponent)
      },
      {
        path: 'stock/categories',
        canActivate: [permissionGuard('stock.read')],
        loadComponent: () => import('./features/stock/category-list/category-list.component').then(m => m.StockCategoryListComponent)
      },
      {
        path: 'stock/new',
        canActivate: [permissionGuard('stock.write')],
        loadComponent: () => import('./features/stock/stock-create/stock-create.component').then(m => m.StockCreateComponent)
      },
      {
        path: 'stock/:id',
        canActivate: [permissionGuard('stock.read')],
        loadComponent: () => import('./features/stock/stock-detail/stock-detail.component').then(m => m.StockDetailComponent)
      },
      {
        path: 'inventory',
        canActivate: [permissionGuard('inventory.read')],
        loadComponent: () => import('./features/inventory/inventory-list/inventory-list.component').then(m => m.InventoryListComponent)
      },
      {
        path: 'inventory/:id',
        canActivate: [permissionGuard('inventory.read')],
        loadComponent: () => import('./features/inventory/inventory-detail/inventory-detail.component').then(m => m.InventoryDetailComponent)
      }
    ]
  },
  {
    path: '**',
    redirectTo: ''
  }
];
