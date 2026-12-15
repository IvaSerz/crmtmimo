def profile_exists(team, local_id):
    from .models import TeamProfile

    return team == local_id and TeamProfile.objects.filter(pk=local_id).exists()
