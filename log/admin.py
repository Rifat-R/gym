from django.contrib import admin

from .models import Entry, Exercise, Prefs, Routine, SetEntry


class SetInline(admin.TabularInline):
    model = SetEntry
    extra = 0


@admin.register(Routine)
class RoutineAdmin(admin.ModelAdmin):
    list_display = ["name", "position"]
    list_editable = ["position"]


@admin.register(Exercise)
class ExerciseAdmin(admin.ModelAdmin):
    list_display = ["name", "routine", "position", "archived"]
    list_filter = ["routine", "archived"]
    search_fields = ["name"]


@admin.register(Entry)
class EntryAdmin(admin.ModelAdmin):
    list_display = ["exercise", "kind", "date", "position", "raw", "needs_review"]
    list_filter = ["kind", "needs_review", "exercise__routine"]
    search_fields = ["raw", "exercise__name"]
    inlines = [SetInline]


admin.site.register(Prefs)
