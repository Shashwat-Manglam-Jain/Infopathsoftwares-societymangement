from django.core.cache import cache

from .models import Branch


class BranchMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def _get_active_branches(self, tenant_schema):
        cache_key = f'branches_active_{tenant_schema}'
        branches = cache.get(cache_key)
        if branches is None:
            branches = list(Branch.objects.filter(status='active'))
            cache.set(cache_key, branches, 300)
        return branches

    def __call__(self, request):
        request.current_branch = None
        request.available_branches = []

        if request.user.is_authenticated:
            schema = getattr(getattr(request, 'tenant', None), 'schema_name', 'default')
            branches = self._get_active_branches(schema)
            branches_by_id = {b.id: b for b in branches}

            if request.user.can_access_all_branches or request.user.is_admin:
                request.available_branches = branches
                branch_id = request.session.get('current_branch_id')
                if branch_id and branch_id != 'all':
                    request.current_branch = branches_by_id.get(int(branch_id))
                if request.current_branch is None and branches:
                    if request.user.branch_id and request.user.branch_id in branches_by_id:
                        request.current_branch = branches_by_id[request.user.branch_id]
                    else:
                        request.current_branch = next((b for b in branches if b.is_head_office), branches[0])
                    request.session['current_branch_id'] = request.current_branch.id
            else:
                if request.user.branch_id and request.user.branch_id in branches_by_id:
                    request.current_branch = branches_by_id[request.user.branch_id]
                    request.available_branches = [request.current_branch]
                    request.session['current_branch_id'] = request.current_branch.id
                elif branches:
                    request.current_branch = next((b for b in branches if b.is_head_office), branches[0])
                    request.available_branches = [request.current_branch]
                    request.session['current_branch_id'] = request.current_branch.id

        response = self.get_response(request)
        return response
