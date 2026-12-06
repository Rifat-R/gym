from .models import Entry


def nav(request):
    if not request.user.is_authenticated:
        return {}
    return {"review_count": Entry.objects.filter(needs_review=True).count()}
