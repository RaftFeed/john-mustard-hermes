"""Brief owner-facing briefing failures; native run diagnostics remain intact."""
from functools import wraps


def _is_john_managed_cron(name):
    raw = str(name or '')
    return raw in {'john.daily_briefing', 'john.heartbeat', 'john.heartbeat.urgent', 'john.nightly_reflection'} or raw.startswith('john.daily_briefing.')


def install():
    from cron import scheduler
    original = scheduler._summarize_cron_failure_for_delivery
    if getattr(original, '_john_briefing_notice', False):
        return

    @wraps(original)
    def summarize(job, error):
        name = job.get('name')
        if not job.get('no_agent') or not _is_john_managed_cron(name):
            return original(job, error)
        if name in {'john.heartbeat', 'john.heartbeat.urgent'}:
            if 'SEND_OUTCOME_UNKNOWN' in (error or ''):
                return 'Pengiriman heartbeat belum terkonfirmasi, jadi tidak dikirim ulang.'
            return 'Heartbeat gagal dijalankan. Cek detailnya lewat status heartbeat.'
        if name == 'john.nightly_reflection':
            return 'Refleksi memori malam gagal dijalankan. Cek detailnya lewat status refleksi.'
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
        if job.get('no_agent') and _is_john_managed_cron(job.get('name')):
            return ''
        return nudge(job)

    scheduler._failure_streak_nudge = brief_nudge
