from django.urls import path

from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("r/<int:pk>/", views.routine, name="routine"),
    path("r/<int:pk>/exercises/", views.exercise_create, name="exercise_create"),
    path("e/<int:pk>/", views.exercise, name="exercise"),
    path("e/<int:pk>/update/", views.exercise_update, name="exercise_update"),
    path("activity/", views.activity, name="activity"),
    path("day/<str:iso>/", views.day_detail, name="day"),
    path("review/", views.review, name="review"),
    path("prefs/", views.prefs_update, name="prefs"),
    path("sets/", views.add_set, name="add_set"),
    path("sets/<int:pk>/", views.set_edit, name="set_edit"),
    path("sets/<int:pk>/delete/", views.set_delete, name="set_delete"),
    path("entries/<int:pk>/sets/", views.entry_sets, name="entry_sets"),
    path("entries/<int:pk>/sets/add/", views.entry_add_set, name="entry_add_set"),
    path("entries/<int:pk>/confirm/", views.entry_confirm, name="entry_confirm"),
    path("entries/<int:pk>/delete/", views.entry_delete, name="entry_delete"),
    path("sw.js", views.service_worker, name="sw"),
    path("manifest.webmanifest", views.manifest, name="manifest"),
]
