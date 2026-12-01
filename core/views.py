from django.contrib.auth.decorators import login_not_required
from django.http import HttpResponse
from django.shortcuts import redirect


def home(request):
    return redirect("tasks:dashboard")


@login_not_required
def healthz(request):
    return HttpResponse("ok", content_type="text/plain")
