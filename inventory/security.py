from urllib.parse import urlencode, urlsplit

from django.shortcuts import render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache


@never_cache
def csrf_failure(request, reason=''):
    login_url = reverse('login')
    if request.path == login_url:
        next_url = request.GET.get('next') or request.POST.get('next', '')
        if next_url.startswith('/') and not next_url.startswith('//'):
            login_url += '?' + urlencode({'next': next_url})
        retry_url = login_url
    else:
        retry_url = reverse('dashboard')
        referer = request.META.get('HTTP_REFERER', '')
        if referer and url_has_allowed_host_and_scheme(referer, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
            parts = urlsplit(referer)
            retry_url = parts.path + ('?' + parts.query if parts.query else '')
    return render(request, 'csrf_failure.html', {'retry_url': retry_url}, status=403)
