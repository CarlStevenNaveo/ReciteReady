from django.urls import path
from . import views

urlpatterns = [
    path('', views.landing_page_view, name='home'),
    path('register/', views.register_view, name='register'),
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('dashboard/', views.role_dashboard_view, name='role_dashboard'),
    path('dashboard/admin-portal/', views.admin_portal_view, name='admin_portal'),
    path('dashboard/admin-portal/users/<int:user_id>/toggle-active/', views.admin_toggle_user_active_view, name='admin_toggle_user_active'),
    path('dashboard/admin-portal/users/<int:user_id>/role/', views.admin_change_user_role_view, name='admin_change_user_role'),
    path('dashboard/admin-portal/decks/<int:deck_id>/toggle-public/', views.admin_toggle_deck_public_view, name='admin_toggle_deck_public'),
    path('dashboard/admin-portal/decks/<int:deck_id>/delete/', views.admin_delete_deck_view, name='admin_delete_deck'),
    path('dashboard/instructor/', views.instructor_dashboard_view, name='instructor_dashboard'),
    path('dashboard/student/', views.student_dashboard_view, name='student_dashboard'),
    path('profile/', views.profile_view, name='profile'),
    path('profile/edit/', views.profile_edit_view, name='profile_edit'),
    path('account/settings/', views.account_settings_view, name='account_settings'),
    path('account/password/', views.change_password_view, name='change_password'),
    path('account/deactivate/', views.deactivate_account_view, name='deactivate_account'),
]
