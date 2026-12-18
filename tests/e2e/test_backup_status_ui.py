"""Synthetic backup warning/retry (#875, вариант А): compact strip on working
pages, full cards only in Настройки; retry never replays a saved business command."""

import json
from pathlib import Path

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e
ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / 'docs/design/evidence/issue-873'


def payload(state, *, snapshot=True):
    return {'state': state, 'last_checked_at': '2026-11-04T09:00:00+00:00',
            'last_snapshot_at': '2026-11-04T08:00:00+00:00' if snapshot else None,
            'last_snapshot_id': 'a' * 32 if snapshot else None,
            'reason_code': 'backup_io_error' if state == 'degraded' else None}


@pytest.mark.parametrize('state,snapshot,strip_expected,card_expected', [
    ('disabled', False, None, 'Автоматические резервные копии выключены.'),
    ('unknown', False, 'Состояние локальной копии неизвестно', 'Состояние резервной копии неизвестно.'),
    ('ready', True, None, 'Резервная копия проверена.'),
    ('degraded', False, 'Локальная копия не обновлена', 'Данные сохранены, резервная копия не обновлена.'),
])
def test_backup_states_are_honest(web_stack, state, snapshot, strip_expected, card_expected):
    page = web_stack.page
    def handler(route):
        route.fulfill(status=200, content_type='application/json', body=json.dumps(payload(state, snapshot=snapshot)))
    page.route('**/api/backup/status*', handler)
    try:
        # Рабочий экран: только компактная строка, полной карточки нет.
        page.goto(web_stack.web_base + '/today', wait_until='networkidle')
        strip = page.get_by_test_id('backup-status-strip')
        expect(page.get_by_test_id('backup-status')).to_have_count(0)
        # Полные сведения — в Настройках.
        if strip_expected is None:
            expect(strip).to_have_count(0)
            page.get_by_role('link', name='Настройки', exact=True).click()
        else:
            expect(strip).to_contain_text(strip_expected)
            strip.click()
        banner = page.get_by_test_id('backup-status')
        expect(banner).to_be_visible()
        expect(banner).to_contain_text(card_expected)
        if state != 'disabled' and not snapshot:
            expect(banner).to_contain_text('Время последней проверенной копии неизвестно.')
        assert 'backup_io_error' not in banner.inner_text()
        assert 'aaaaaaaa' not in banner.inner_text()
    except Exception:
        web_stack.capture_failure()
        raise
    finally:
        page.unroute('**/api/backup/status*', handler)


@pytest.mark.parametrize('width,theme,success', [(390, 'light', True), (1280, 'dark', False)])
def test_retry_is_bounded_and_does_not_repeat_business_save(web_stack, width, theme, success):
    page = web_stack.page
    phase = [payload('degraded')]
    held = []
    posts = []
    def status_handler(route):
        route.fulfill(status=200, content_type='application/json', body=json.dumps(phase[0]))
    def retry_handler(route):
        held.append(route)
    def request_seen(request):
        if request.method in {'POST', 'PUT', 'DELETE', 'PATCH'}:
            posts.append(request.url.split('/api/', 1)[-1].split('?', 1)[0])
    page.route('**/api/backup/status*', status_handler)
    page.route('**/api/backup/check*', retry_handler)
    page.on('request', request_seen)
    page.set_viewport_size({'width': width, 'height': 900})
    page.add_init_script(f"localStorage.setItem('theme', '{theme}');")
    try:
        page.goto(web_stack.web_base + '/today', wait_until='domcontentloaded')
        # Вариант А: на рабочем экране только строка-предупреждение со ссылкой.
        strip = page.get_by_test_id('backup-status-strip')
        expect(strip).to_contain_text('Локальная копия не обновлена')
        expect(page.get_by_test_id('backup-status')).to_have_count(0)
        expect(page.get_by_role('button', name='Повторить проверку резервной копии')).to_have_count(0)
        EVIDENCE.mkdir(parents=True, exist_ok=True)
        strip.screenshot(path=str(EVIDENCE / f'backup-strip-{width}-{theme}.png'))
        strip.click()
        banner = page.get_by_test_id('backup-status')
        expect(banner).to_be_visible()
        button = banner.get_by_role('button', name='Повторить проверку резервной копии', exact=True)
        expect(button).to_be_enabled()
        banner.screenshot(path=str(EVIDENCE / f'backup-card-{width}-{theme}.png'))
        button.focus()
        button.press("Enter")
        pending = banner.get_by_role('button', name='Проверяем резервную копию…', exact=True)
        expect(pending).to_be_disabled()
        pending.evaluate('(button) => button.click()')
        assert len(held) == 1
        assert held[0].request.post_data_json == {}
        if success:
            phase[0] = payload('ready')
            held.pop().fulfill(status=200, content_type='application/json', body=json.dumps(phase[0]))
            expect(banner).to_contain_text('Резервная копия проверена.')
            expect(banner.get_by_role('button')).to_have_count(0)
        else:
            held.pop().fulfill(status=503, content_type='application/json', body='{}')
            expect(banner).to_contain_text('Данные сохранять повторно не нужно.')
            expect(button).to_be_enabled()
        assert posts == ['backup/check']
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
    except Exception:
        web_stack.capture_failure()
        raise
    finally:
        for route in held:
            route.abort()
        page.remove_listener('request', request_seen)
        page.unroute('**/api/backup/status*', status_handler)
        page.unroute('**/api/backup/check*', retry_handler)


@pytest.mark.parametrize('reason,width,theme', [
    ('backup_retention_failed', 390, 'light'),
    ('backup_reset_pins_unknown', 1280, 'dark'),
])
def test_verified_copy_with_maintenance_warning_can_retry_only_backup(web_stack, reason, width, theme):
    page = web_stack.page
    status = {**payload('ready'), 'reason_code': reason}
    posts = []
    def read(route):
        route.fulfill(status=200, content_type='application/json', body=json.dumps(status))
    def retry(route):
        posts.append(route.request.url.split('/api/', 1)[-1].split('?', 1)[0])
        assert route.request.post_data_json == {}
        route.fulfill(status=200, content_type='application/json', body=json.dumps(payload('ready')))
    page.route('**/api/backup/status*', read)
    page.route('**/api/backup/check*', retry)
    page.set_viewport_size({'width': width, 'height': 900})
    page.add_init_script(f"localStorage.setItem('theme', '{theme}');")
    try:
        page.goto(web_stack.web_base + '/today', wait_until='networkidle')
        strip = page.get_by_test_id('backup-status-strip')
        expect(page.get_by_test_id('backup-status')).to_have_count(0)
        if reason == 'backup_retention_failed':
            expect(strip).to_have_count(0)
            page.get_by_role('link', name='Настройки', exact=True).click()
            message = 'Приложение повторит очистку автоматически'
        else:
            expect(strip).to_contain_text('Очистка копий приостановлена')
            EVIDENCE.mkdir(parents=True, exist_ok=True)
            strip.screenshot(path=str(EVIDENCE / f'maintenance-strip-{width}-{theme}.png'))
            strip.click()
            message = 'Очистка старых копий приостановлена'
        banner = page.get_by_test_id('backup-status')
        expect(banner).to_be_visible()
        expect(banner).to_contain_text('Резервная копия проверена.')
        expect(banner).to_contain_text(message)
        expect(banner).not_to_contain_text('резервная копия не обновлена')
        assert reason not in banner.inner_text()
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        button = banner.get_by_role('button', name='Повторить проверку резервной копии', exact=True)
        button.focus()
        button.press('Enter')
        expect(banner).not_to_contain_text(message)
        expect(button).to_have_count(0)
        assert posts == ['backup/check']
    except Exception:
        web_stack.capture_failure()
        raise
    finally:
        page.unroute('**/api/backup/status*', read)
        page.unroute('**/api/backup/check*', retry)


def test_backups_anchor_heading_stays_visible_after_coverage_loads(web_stack):
    """Регрессия #873-1: на холодном кэше асинхронная загрузка покрытия над
    секцией копий не должна уводить уже сфокусированный заголовок за экран."""
    import time

    from tests.e2e.test_cloud_backup_status_ui import payload as cloud_payload

    source_page = web_stack.page
    page = source_page.context.new_page()
    page.set_viewport_size({'width': 390, 'height': 844})
    local_data = {**payload('ready'), 'reason_code': 'backup_reset_pins_unknown'}
    cloud_data = cloud_payload('degraded')

    def local_handler(route):
        route.fulfill(status=200, content_type='application/json', body=json.dumps(local_data))

    def cloud_handler(route):
        route.fulfill(status=200, content_type='application/json', body=json.dumps(cloud_data))

    def coverage_slow(route):
        time.sleep(2.5)
        route.continue_()

    page.route('**/api/backup/status*', local_handler)
    page.route('**/api/backup/cloud/status*', cloud_handler)
    page.route('**/api/sync/coverage*', coverage_slow)
    try:
        page.goto(web_stack.web_base + '/today')
        strip = page.get_by_test_id('backup-status-strip')
        expect(strip).to_contain_text('Обновление облачной копии не подтверждено')
        expect(strip).to_contain_text('Очистка копий приостановлена')
        strip.click()
        heading = page.get_by_role('heading', name='Резервные копии', exact=True)
        expect(heading).to_be_visible()
        expect(heading).to_be_focused()
        box_before = heading.bounding_box()
        assert box_before is not None
        # Покрытие догружается с задержкой; заголовок копий обязан остаться в окне.
        expect(page.get_by_text('Покрытие ежедневных сигналов', exact=True)).to_be_visible(timeout=15_000)
        box_after = heading.bounding_box()
        assert box_after is not None
        assert box_after['y'] < 844, box_after
        expect(heading).to_be_focused()
        EVIDENCE.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(EVIDENCE / 'settings-backups-anchor-390.png'))
    finally:
        page.unroute('**/api/sync/coverage*', coverage_slow)
        page.unroute('**/api/backup/cloud/status*', cloud_handler)
        page.unroute('**/api/backup/status*', local_handler)
        page.close()


def test_cloud_warning_stays_visible_during_local_retry(web_stack):
    """Регрессия #873-2: пока идёт локальный повтор, известная проблема облака
    не должна исчезать со строки в layout (ни во время, ни после ошибки/успеха)."""
    from tests.e2e.test_cloud_backup_status_ui import payload as cloud_payload

    page = web_stack.page
    phase = [payload('degraded')]
    held = []
    posts = []

    def status_handler(route):
        route.fulfill(status=200, content_type='application/json', body=json.dumps(phase[0]))

    def cloud_handler(route):
        route.fulfill(status=200, content_type='application/json', body=json.dumps(cloud_payload('degraded')))

    def retry_handler(route):
        held.append(route)

    def request_seen(request):
        if request.method == 'POST' and '/api/backup/check' in request.url:
            posts.append(request.url)

    page.route('**/api/backup/status*', status_handler)
    page.route('**/api/backup/cloud/status*', cloud_handler)
    page.route('**/api/backup/check*', retry_handler)
    page.on('request', request_seen)
    try:
        # Старт с «Сегодня» через строку: провайдер уже держит обе ошибки,
        # переход в Настройки не зависит от SWR-кэша прошлых тестов модуля.
        page.goto(web_stack.web_base + '/today', wait_until='domcontentloaded')
        strip = page.get_by_test_id('backup-status-strip')
        expect(strip).to_contain_text('Обновление облачной копии не подтверждено')
        strip.click()
        banner = page.get_by_test_id('backup-status')
        button = banner.get_by_role('button', name='Повторить проверку резервной копии', exact=True)
        expect(button).to_be_enabled()
        button.focus()
        button.press('Enter')
        expect(banner.get_by_role('button', name='Проверяем резервную копию…', exact=True)).to_be_disabled()

        # Клиентский переход на «Сегодня» во время pending: облако видно.
        page.get_by_role('link', name='Сегодня', exact=True).click()
        strip = page.get_by_test_id('backup-status-strip')
        expect(strip).to_contain_text('Обновление облачной копии не подтверждено')
        assert len(held) == 1

        # Ошибка повтора: облачная причина остаётся, повторный POST не уходит.
        held.pop().fulfill(status=503, content_type='application/json', body='{}')
        expect(strip).to_contain_text('Обновление облачной копии не подтверждено')
        assert len(posts) == 1, posts

        # Успешный повтор: локальная причина уходит, облачная остаётся.
        page.get_by_role('link', name='Настройки', exact=True).click()
        banner = page.get_by_test_id('backup-status')
        button = banner.get_by_role('button', name='Повторить проверку резервной копии', exact=True)
        expect(button).to_be_enabled()
        button.click()
        expect(banner.get_by_role('button', name='Проверяем резервную копию…', exact=True)).to_be_disabled()
        assert len(held) == 1
        phase[0] = payload('ready')
        held.pop().fulfill(status=200, content_type='application/json', body=json.dumps(phase[0]))
        expect(banner).to_contain_text('Резервная копия проверена.')
        page.get_by_role('link', name='Сегодня', exact=True).click()
        strip = page.get_by_test_id('backup-status-strip')
        expect(strip).to_contain_text('Обновление облачной копии не подтверждено')
        expect(strip).not_to_contain_text('Локальная копия не обновлена')
        assert len(posts) == 2, posts
    except Exception:
        web_stack.capture_failure()
        raise
    finally:
        for route in held:
            route.abort()
        page.remove_listener('request', request_seen)
        page.unroute('**/api/backup/status*', status_handler)
        page.unroute('**/api/backup/cloud/status*', cloud_handler)
        page.unroute('**/api/backup/check*', retry_handler)
