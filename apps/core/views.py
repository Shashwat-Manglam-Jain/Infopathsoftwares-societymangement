from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import cache_control
from django.views.decorators.http import require_POST

from apps.accounts.permissions import admin_required

from .avatar import generate_avatar
from .forms import DescriptionMasterForm, SetupMasterForm, StandardSetupForm
from .models import DescriptionMaster, SetupMaster, StandardSetup


@cache_control(max_age=86400, public=True)
def avatar_view(request, name, size=80):
    size = min(max(int(size), 16), 256)
    png = generate_avatar(name, size)
    return HttpResponse(png, content_type='image/png')


def error_403(request, exception=None):
    return render(request, '403.html', status=403)


def error_404(request, exception=None):
    return render(request, '404.html', status=404)


def error_500(request):
    return render(request, '500.html', status=500)


# ---------------------------------------------------------------------------
# Standard Setup (singleton)
# ---------------------------------------------------------------------------


@admin_required
def standard_setup(request):
    obj, _created = StandardSetup.objects.get_or_create(pk=1)
    if request.method == 'POST':
        form = StandardSetupForm(request.POST, instance=obj)
        if form.is_valid():
            form.save()
            messages.success(request, _('Standard Setup saved.'))
            return redirect('core:standard_setup')
    else:
        form = StandardSetupForm(instance=obj)
    return render(request, 'core/standard_setup.html', {'form': form, 'title': _('Standard Setup')})


# ---------------------------------------------------------------------------
# Setup Master (singleton)
# ---------------------------------------------------------------------------


@admin_required
def setup_master(request):
    obj, _created = SetupMaster.objects.get_or_create(pk=1)
    if request.method == 'POST':
        form = SetupMasterForm(request.POST, instance=obj)
        if form.is_valid():
            form.save()
            messages.success(request, _('Setup Master saved.'))
            return redirect('core:setup_master')
    else:
        form = SetupMasterForm(instance=obj)
    return render(request, 'core/setup_master.html', {'form': form, 'title': _('Setup Master')})


# ---------------------------------------------------------------------------
# Description Master (list / create / edit / delete)
# ---------------------------------------------------------------------------


@admin_required
def description_list(request):
    descriptions = DescriptionMaster.objects.all()
    return render(
        request,
        'core/description_list.html',
        {'descriptions': descriptions, 'title': _('Description Master')},
    )


@admin_required
def description_create(request):
    if request.method == 'POST':
        form = DescriptionMasterForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, _('Description created.'))
            return redirect('core:description_list')
    else:
        form = DescriptionMasterForm()
    return render(
        request,
        'core/description_form.html',
        {'form': form, 'title': _('Add Description')},
    )


@admin_required
def description_edit(request, pk):
    obj = get_object_or_404(DescriptionMaster, pk=pk)
    if request.method == 'POST':
        form = DescriptionMasterForm(request.POST, instance=obj)
        if form.is_valid():
            form.save()
            messages.success(request, _('Description updated.'))
            return redirect('core:description_list')
    else:
        form = DescriptionMasterForm(instance=obj)
    return render(
        request,
        'core/description_form.html',
        {'form': form, 'title': _('Edit Description')},
    )


@admin_required
@require_POST
def description_delete(request, pk):
    obj = get_object_or_404(DescriptionMaster, pk=pk)
    obj.delete()
    messages.success(request, _('Description deleted.'))
    return redirect('core:description_list')
