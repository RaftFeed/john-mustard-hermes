"""Brief owner-facing briefing failures; native run diagnostics remain intact."""
from functools import wraps


def install():
    from cron import scheduler
    original = scheduler._summarize_cron_failure_for_delivery
    if getattr(original, '_john_briefing_notice', False):
        return

    @wraps(original)
    def summarize(job, error):
        if job.get('name') != 'john.daily_briefing' or not job.get('no_agent'):
            return original(job, error)
        if 'SEND_OUTCOME_UNKNOWN' in (error or ''):
            return ('Pengiriman briefing hari ini belum terkonfirmasi, jadi belum aku kirim ulang '
                    'supaya tidak dobel. Perlu cek status pengiriman dulu.')
        return ('Briefing hari ini belum berhasil dikonfirmasi terkirim. '
                'Detail kendalanya sudah disimpan untuk diperiksa.')

    summarize._john_briefing_notice = True
    scheduler._summarize_cron_failure_for_delivery = summarize
    nudge = scheduler._failure_streak_nudge

    @wraps(nudge)
    def brief_nudge(job):
        if job.get('name') == 'john.daily_briefing' and job.get('no_agent'):
            return ''
        return nudge(job)

    scheduler._failure_streak_nudge = brief_nudge
