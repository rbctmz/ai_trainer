from garminconnect import Garmin
from datetime import datetime, timedelta
import logging

garmin_logger = logging.getLogger("garmin_sync")

# Импорт garth клиента
try:
    from .garth_client import GarthClient
    GARTH_AVAILABLE = True
except ImportError:
    try:
        from garth_client import GarthClient
        GARTH_AVAILABLE = True
    except ImportError:
        GARTH_AVAILABLE = False
        garmin_logger.warning("garth_client не найден, использование только garminconnect")


def _summarize_auth_error(error):
    """Normalize noisy garminconnect auth failures into one actionable message."""
    raw_message = str(error or "").strip()
    normalized = raw_message.lower()
    has_rate_limit = "429" in normalized or "rate limited" in normalized
    has_portal_403 = (
        "portal login failed" in normalized and "403" in normalized
    ) or (
        "all login strategies exhausted" in normalized and "403" in normalized
    )
    has_invalid_credentials = (
        "401 unauthorized" in normalized
        or "invalid username or password" in normalized
    )
    has_widget_fallback_noise = (
        "unexpected title" in normalized
        or "garmin authentication application" in normalized
    )

    detail_parts = []
    if has_rate_limit:
        detail_parts.append("Garmin временно ограничил вход с этого IP (429).")
    if has_portal_403:
        detail_parts.append("Portal login Garmin завершился HTTP 403.")
    if has_invalid_credentials:
        detail_parts.append("Garmin также вернул 401 Unauthorized.")
    if has_widget_fallback_noise:
        detail_parts.append("Встроенный widget fallback тоже не подтвердил логин.")

    if has_rate_limit and has_portal_403:
        summary = (
            "Garmin сначала ограничил вход с этого IP (429), а затем заблокировал portal login "
            "через HTTP 403. Это больше похоже на временную provider-side блокировку, чем на ошибку Planning. "
            "Подождите 30-60 минут, отключите VPN/relay/adblock при наличии и попробуйте другую сеть."
        )
        kind = "rate_limited_with_portal_403"
    elif has_portal_403:
        summary = (
            "Garmin отклонил portal login через HTTP 403. Это похоже на временную блокировку "
            "или защиту на стороне Garmin, а не на ошибку Planning. Попробуйте повторить вход позже, "
            "без VPN/relay/adblock, либо с другой сети."
        )
        kind = "portal_forbidden"
    elif has_rate_limit and has_invalid_credentials:
        summary = (
            "Garmin временно ограничил вход с этого IP (429), а повторная авторизация "
            "завершилась 401 Unauthorized. Подождите 30-60 минут или смените сеть, "
            "затем перепроверьте логин и пароль."
        )
        kind = "rate_limited_with_401"
    elif has_rate_limit:
        summary = (
            "Garmin временно ограничил вход с этого IP (429). "
            "Подождите 30-60 минут или попробуйте другую сеть."
        )
        kind = "rate_limited"
    elif has_invalid_credentials:
        summary = (
            "Garmin отклонил логин или пароль (401 Unauthorized). "
            "Проверьте введенные учетные данные."
        )
        kind = "invalid_credentials"
    elif has_widget_fallback_noise:
        summary = (
            "Garmin не подтвердил fallback-авторизацию через widget flow. "
            "Попробуйте повторить вход позже."
        )
        kind = "widget_fallback"
    else:
        summary = raw_message or "Не удалось авторизоваться в Garmin Connect."
        kind = "unknown"

    return {
        "kind": kind,
        "summary": summary,
        "details": " ".join(detail_parts).strip(),
        "raw": raw_message,
    }

class GarminClient:
    def __init__(self):
        self.client = None
        self.garth_client = GarthClient() if GARTH_AVAILABLE else None
        self.is_authenticated = False
        self.auth_error = None
        self.auth_error_raw = None
        self.auth_error_kind = None
        self.last_error = None
        self.use_garth = False

    def _clear_last_error(self):
        """Очищает последнюю не-UI ошибку клиента."""
        self.last_error = None

    def _remember_error(self, context, message):
        """Сохраняет ошибку для последующей отрисовки в UI-слое."""
        self.last_error = {
            "context": context,
            "message": message,
        }
        garmin_logger.error(f"{context}: {message}")

    def pop_last_error(self):
        """Возвращает и очищает последнюю ошибку клиента."""
        error = self.last_error
        self.last_error = None
        return error
    
    def authenticate(self, email, password, *, noninteractive=False):
        """Authenticate through garminconnect. garth remains diagnostics-only."""
        try:
            def refuse_mfa():
                raise RuntimeError("Garmin MFA requires manual login")

            self.client = (Garmin(email, password, prompt_mfa=refuse_mfa)
                           if noninteractive else Garmin(email, password))
            self.client.login()
            self.is_authenticated = True
            self.auth_error = None
            self.auth_error_raw = None
            self.auth_error_kind = None
            self._clear_last_error()
            self.use_garth = False
            garmin_logger.info("Авторизация через garminconnect успешна")
            return True
        except Exception as e:
            error_info = _summarize_auth_error(e)
            self.auth_error = error_info["summary"]
            self.auth_error_raw = error_info["raw"]
            self.auth_error_kind = error_info["kind"]
            self.is_authenticated = False
            self.use_garth = False
            garmin_logger.error(
                "Ошибка авторизации через garminconnect: %s [%s]",
                self.auth_error,
                self.auth_error_kind,
            )
            if self.auth_error_raw and self.auth_error_raw != self.auth_error:
                garmin_logger.debug("Технические детали авторизации Garmin: %s", self.auth_error_raw)
            return False
    
    def get_activities(self, start_date, end_date, limit=100):
        """Получение активностей за период"""
        if not self.is_authenticated:
            return []
        
        # Если используем garth, пробуем его методы
        if self.use_garth and self.garth_client:
            try:
                import garth
                # Получаем активности через garth
                activities = garth.connectapi(
                    "/activitylist-service/activities/search/activities",
                    params={
                        "start": 0,
                        "limit": limit,
                        "startDate": start_date.strftime("%Y-%m-%d"),
                        "endDate": end_date.strftime("%Y-%m-%d")
                    }
                )
                if activities and isinstance(activities, list):
                    self._clear_last_error()
                    garmin_logger.debug("Получено %d активностей через garth", len(activities))
                    return activities[:limit]
                else:
                    garmin_logger.debug("garth не вернул активности, пробуем альтернативный метод")
            except Exception as e:
                garmin_logger.debug("Ошибка получения активностей через garth: %s", e)
        
        # Используем стандартный garminconnect клиент
        if self.client:
            try:
                activities = self.client.get_activities_by_date(
                    start_date.strftime("%Y-%m-%d"),
                    end_date.strftime("%Y-%m-%d"),
                    activitytype=None
                )
                self._clear_last_error()
                return activities[:limit] if activities else []
            except Exception as e:
                self._remember_error("activities", f"Ошибка получения активностей: {e}")
                return []

        self._remember_error("activities", "Нет доступного клиента для получения активностей")
        return []
    
    def get_activity_details(self, activity_id):
        """Детальная информация об активности"""
        if not self.is_authenticated:
            return None
        
        # Если используем garth, пробуем его методы
        if self.use_garth and self.garth_client:
            try:
                import garth
                activity_details = garth.connectapi(f"/activity-service/activity/{activity_id}")
                if activity_details:
                    self._clear_last_error()
                    garmin_logger.debug("Детали активности %s получены через garth", activity_id)
                    return activity_details
            except Exception as e:
                garmin_logger.debug("Ошибка получения деталей активности через garth: %s", e)
        
        # Используем стандартный garminconnect клиент
        if self.client:
            try:
                activity_details = self.client.get_activity_by_id(activity_id)
                self._clear_last_error()
                return activity_details
            except Exception as e:
                self._remember_error("activity_details", f"Ошибка получения деталей активности: {e}")
                return None

        self._remember_error("activity_details", "Нет доступного клиента для получения деталей активности")
        return None

    def get_activity_splits(self, activity_id):
        """Круги/этапы активности без тяжёлых секундных потоков."""
        if not self.is_authenticated:
            return None

        if self.use_garth and self.garth_client:
            try:
                import garth

                splits = garth.connectapi(
                    f"/activity-service/activity/{activity_id}/splits"
                )
                if splits:
                    self._clear_last_error()
                    return splits
            except Exception as e:
                garmin_logger.debug(
                    "Ошибка получения кругов активности через garth: %s", e
                )

        if self.client:
            try:
                splits = self.client.get_activity_splits(str(activity_id))
                self._clear_last_error()
                return splits
            except Exception as e:
                self._remember_error(
                    "activity_splits",
                    f"Ошибка получения кругов активности: {e}",
                )
                return None

        self._remember_error(
            "activity_splits",
            "Нет доступного клиента для получения кругов активности",
        )
        return None
    
    def get_hrv_data(self, date):
        """Получение HRV данных за день"""
        if not self.is_authenticated:
            return None
        
        # Если используем garth, пробуем его методы сначала
        if self.use_garth and self.garth_client:
            hrv_data = self.garth_client.get_hrv_data_garth(date)
            if hrv_data:
                return hrv_data
        
        # Используем стандартный garminconnect клиент
        if self.client:
            try:
                result = self.client.get_hrv_data(date.strftime("%Y-%m-%d"))
                self._clear_last_error()
                return result
            except Exception as e:
                self._remember_error("hrv_data", f"Ошибка получения HRV за {date.strftime('%Y-%m-%d')}: {e}")
                return None
        
        return None
    
    def get_stress_data(self, date):
        """Получение данных о стрессе за день"""
        if not self.is_authenticated:
            return None
        
        # Если используем garth, пробуем его методы сначала
        if self.use_garth and self.garth_client:
            stress_data = self.garth_client.get_stress_data_garth(date)
            if stress_data:
                return stress_data
        
        # Используем стандартный garminconnect клиент как fallback
        if self.client:
            try:
                garmin_logger.debug("Пробуем получить стресс через garminconnect для %s", date.strftime('%Y-%m-%d'))
                stress_result = self.client.get_stress_data(date.strftime("%Y-%m-%d"))
                if stress_result:
                    garmin_logger.debug("Стресс получен через garminconnect: %s", type(stress_result))
                    # Конвертируем в нужный формат
                    if isinstance(stress_result, list) and len(stress_result) > 0:
                        # Берем средний стресс за день
                        total_stress = sum(item.get('stressLevel', 0) for item in stress_result if item.get('stressLevel'))
                        count = len([item for item in stress_result if item.get('stressLevel')])
                        if count > 0:
                            avg_stress = total_stress / count
                            return {'avgStressLevel': avg_stress}
                    elif isinstance(stress_result, dict):
                        avg = stress_result.get('avgStressLevel') or stress_result.get('averageStressLevel')
                        if avg:
                            self._clear_last_error()
                            return {'avgStressLevel': avg}
                self._clear_last_error()
                return stress_result
            except Exception as e:
                garmin_logger.debug("Стресс данные недоступны через garminconnect: %s", e)
                self._remember_error("stress_data", f"Ошибка получения стресса за {date.strftime('%Y-%m-%d')}: {e}")
                return None
        
        return None
    
    def get_body_battery_data(self, date):
        """Получение данных Body Battery (восстановление) за день"""
        if not self.is_authenticated:
            return None
        
        # Если используем garth, пробуем его методы сначала
        if self.use_garth and self.garth_client:
            battery_data = self.garth_client.get_body_battery_garth(date)
            if battery_data:
                return battery_data
        
        # Используем стандартный garminconnect клиент
        if self.client:
            try:
                # Body Battery возвращает данные за период
                date_str = date.strftime("%Y-%m-%d")
                result = self.client.get_body_battery(date_str, date_str)
                self._clear_last_error()
                return result
            except Exception as e:
                self._remember_error("body_battery", f"Ошибка получения Body Battery за {date.strftime('%Y-%m-%d')}: {e}")
                return None
        
        return None
    
    def get_user_profile(self):
        """Получение профиля пользователя"""
        if not self.is_authenticated:
            return None
            
        # Если используем garth, пробуем его методы сначала
        if self.use_garth and self.garth_client:
            profile = self.garth_client.get_user_profile()
            if profile:
                self._clear_last_error()
                return profile
        
        # Используем стандартный garminconnect клиент
        if self.client:
            try:
                profile = self.client.get_user_profile()
                if isinstance(profile, dict):
                    normalized_profile = dict(profile)
                    display_name = getattr(self.client, "display_name", None)
                    full_name = getattr(self.client, "full_name", None)

                    if display_name:
                        normalized_profile.setdefault('displayName', display_name)
                        normalized_profile.setdefault('display_name', display_name)
                    if full_name:
                        normalized_profile.setdefault('fullName', full_name)
                        normalized_profile.setdefault('full_name', full_name)

                    self._clear_last_error()
                    return normalized_profile

                self._clear_last_error()
                return profile
            except Exception as e:
                self._remember_error("user_profile", f"Ошибка получения профиля: {e}")
                return None
        
        return None
    
    def get_device_info(self):
        """Получение информации об устройствах"""
        if not self.is_authenticated:
            return []
            
        try:
            devices = self.client.get_devices()
            return devices if devices else []
        except Exception:
            return []
    
    def disconnect(self):
        """Отключение от Garmin Connect"""
        self.client = None
        if self.garth_client:
            self.garth_client.disconnect()
        self.is_authenticated = False
        self.auth_error = None
        self.auth_error_raw = None
        self.auth_error_kind = None
        self._clear_last_error()
        self.use_garth = False
    
    # =================== НОВЫЕ МЕТОДЫ ФАЗА 1 ===================
    
    def get_sleep_data(self, date):
        """Получение данных сна за конкретную ночь с поддержкой garth"""
        if not self.is_authenticated:
            garmin_logger.warning("🔒 Попытка получения данных сна без авторизации")
            return None
        
        date_str = date.strftime("%Y-%m-%d")
        method_errors = []
        garmin_logger.info(f"😴 Получение данных сна для {date_str} (garth: {self.use_garth})")
        
        # Если используем garth, пробуем его методы
        if self.use_garth and self.garth_client:
            garmin_logger.debug(f"🚀 Использование garth для получения данных сна {date_str}")
            result = self.garth_client.get_sleep_data_garth(date)
            if result:
                garmin_logger.info(f"✅ Данные сна получены через garth для {date_str}")
                return result
            else:
                garmin_logger.warning(f"❌ garth не смог получить данные сна для {date_str}")
        
        # Используем стандартные методы garminconnect
        if self.client:
            methods_to_try = [
                ('get_sleep_data', lambda: self.client.get_sleep_data(date_str)),
                ('get_stats_and_body', lambda: self.client.get_stats_and_body(date_str)),
            ]
            
            for method_name, method_func in methods_to_try:
                try:
                    result = method_func()
                    if result:
                        garmin_logger.debug("Данные сна получены через %s для %s", method_name, date_str)
                        self._clear_last_error()
                        return result
                except Exception as e:
                    garmin_logger.debug("%s failed for %s: %s", method_name, date_str, e)
                    method_errors.append(f"{method_name}: {e}")
                    continue

        # Если ничего не сработало
        garmin_logger.warning("Все методы получения данных сна не сработали для %s", date_str)
        if method_errors:
            self._remember_error("sleep_data", f"Ошибка получения сна за {date_str}: {'; '.join(method_errors[:2])}")
        return None
    
    def get_resting_heart_rate(self, date):
        """Получение пульса покоя за день"""
        if not self.is_authenticated:
            return None

        date_str = date.strftime("%Y-%m-%d")
        # garminconnect >= 0.3 переименовал метод в get_rhr_day
        methods_to_try = [
            ('get_rhr_day', lambda: self.client.get_rhr_day(date_str)),
            ('get_resting_heart_rate', lambda: self.client.get_resting_heart_rate(date_str)),
        ]

        method_errors = []
        for method_name, method_func in methods_to_try:
            if not hasattr(self.client, method_name):
                continue
            try:
                rhr_data = method_func()
            except Exception as e:
                method_errors.append(f"{method_name}: {e}")
                continue
            if rhr_data:
                self._clear_last_error()
                return self._normalize_rhr_payload(rhr_data)

        if method_errors:
            self._remember_error("resting_heart_rate", f"Ошибка получения пульса покоя за {date_str}: {'; '.join(method_errors[:2])}")
        return None

    # Порядок полей фиксирован (issue #557): GMT/UTC-значения конвертируются в
    # таймзону атлета, локальные/календарные берутся как есть.
    _RHR_OBSERVATION_FIELDS = (
        ('startTimeGMT', 'utc'),
        ('startTimeLocal', 'athlete_local'),
        ('timestamp', 'utc'),
        ('calendarDate', 'athlete_local'),
        ('date', 'athlete_local'),
    )

    @classmethod
    def _rhr_observed_at(cls, entry):
        """Дата измерения RHR из payload или None, если её там нет."""
        from utils.observation_provenance import observation_local_date

        if not isinstance(entry, dict):
            return None
        for field, source in cls._RHR_OBSERVATION_FIELDS:
            resolved = observation_local_date(entry.get(field), source=source)
            if resolved is not None:
                return resolved.isoformat()
        return None

    @classmethod
    def _normalize_rhr_payload(cls, rhr_data):
        """Привести ответ RHR к {'restingHeartRate': N, 'observedAt': дата|None}"""
        if isinstance(rhr_data, dict):
            if rhr_data.get('restingHeartRate') is not None:
                return {**rhr_data, 'observedAt': cls._rhr_observed_at(rhr_data)}
            # get_rhr_day (garminconnect >= 0.3) отдаёт allMetrics.metricsMap
            metrics = rhr_data.get('allMetrics') or {}
            entries = (metrics.get('metricsMap') or {}).get('WELLNESS_RESTING_HEART_RATE')
            if isinstance(entries, list) and entries and isinstance(entries[0], dict):
                value = entries[0].get('value')
                if value is not None:
                    return {
                        'restingHeartRate': value,
                        'observedAt': cls._rhr_observed_at(entries[0]),
                    }
        return rhr_data
    
    def get_daily_steps(self, date):
        """Получение шагов и общей активности за день"""
        if not self.is_authenticated:
            return None
        
        try:
            steps_data = self.client.get_steps_data(date.strftime("%Y-%m-%d"))
            return steps_data
        except Exception:
            # Используем альтернативный метод
            try:
                return self.client.get_stats(date.strftime("%Y-%m-%d"))
            except Exception:
                return None
    
    def get_daily_summary(self, date):
        """Получение общей сводки за день"""
        if not self.is_authenticated:
            return None
        
        try:
            summary = self.client.get_stats(date.strftime("%Y-%m-%d"))
            self._clear_last_error()
            return summary
        except Exception as e:
            self._remember_error("daily_summary", f"Ошибка получения сводки за {date.strftime('%Y-%m-%d')}: {e}")
            return None

    def _fetch_optional_daily_metric(self, date, error_key, error_label, *method_names):
        """Пробует по очереди известные имена метода клиента для необязательного
        wellness-сигнала, которого может не быть в установленной версии
        garminconnect/garth. Если будущая версия клиента добавит один из
        method_names, сбор начнётся автоматически без изменений в вызывающем коде."""
        if not self.is_authenticated or not self.client:
            return None

        date_str = date.strftime("%Y-%m-%d")
        for method_name in method_names:
            method = getattr(self.client, method_name, None)
            if not callable(method):
                continue
            try:
                result = method(date_str)
                self._clear_last_error()
                return result
            except Exception as e:
                self._remember_error(error_key, f"Ошибка получения {error_label} за {date_str}: {e}")
                continue

        return None

    def get_respiration_data(self, date):
        """Получение дневных данных дыхания, если Garmin/device их отдаёт."""
        return self._fetch_optional_daily_metric(date, "respiration", "respiration", "get_respiration_data")

    def get_spo2_data(self, date):
        """Получение дневных SpO2 данных, если Garmin/device их отдаёт."""
        return self._fetch_optional_daily_metric(date, "spo2", "SpO2", "get_spo2_data")

    def get_skin_temperature_data(self, date):
        """Получение данных температуры кожи/запястья, если Garmin/device их отдаёт."""
        return self._fetch_optional_daily_metric(
            date,
            "skin_temperature",
            "skin temperature",
            "get_skin_temperature_data",
            "get_skin_temp_data",
            "get_wrist_temperature_data",
        )
    
    def get_training_status(self):
        """Получение текущего статуса тренированности"""
        if not self.is_authenticated:
            return None
        
        # Пробуем разные методы получения статуса тренированности
        from datetime import datetime
        now = datetime.now()
        current_date = now.strftime("%Y-%m-%d")
        start_date = (now - timedelta(days=30)).strftime("%Y-%m-%d")

        methods_to_try = []

        if self.use_garth and self.garth_client:
            methods_to_try.append(
                ('garth_get_training_status', lambda d=current_date: self.garth_client.get_training_status(d))
            )
            methods_to_try.append(
                (
                    'garth_get_progress_summary_between_dates',
                    lambda start=start_date, end=current_date: self.garth_client.get_progress_summary_between_dates(start, end)
                )
            )

        if self.client:
            methods_to_try.append(
                ('get_training_status', lambda d=current_date: self.client.get_training_status(d))
            )
            methods_to_try.append(
                (
                    'get_progress_summary_between_dates',
                    lambda start=start_date, end=current_date: self.client.get_progress_summary_between_dates(start, end)
                )
            )

        if not methods_to_try:
            garmin_logger.warning("Нет доступных клиентов для получения статуса тренированности")
            return None

        method_errors = []
        for method_name, method_func in methods_to_try:
            try:
                result = method_func()
                if result:
                    garmin_logger.debug("Статус тренированности получен через %s", method_name)
                    try:
                        garmin_logger.debug("TRAINING STATUS RAW (%s): %s", method_name, result)
                    except Exception:
                        # Логирование не должно ломать вызов: сломанный __str__ у
                        # provider-объекта — не ошибка получения статуса тренированности.
                        pass
                    self._clear_last_error()
                    return result
            except Exception as e:
                garmin_logger.debug("%s failed: %s", method_name, e)
                method_errors.append(f"{method_name}: {e}")
                continue

        garmin_logger.warning("Все методы получения статуса тренированности не сработали")
        if method_errors:
            self._remember_error("training_status", f"Ошибка получения training status: {'; '.join(method_errors[:2])}")
        return None
    
    def get_vo2_max(self):
        """Получение текущего VO2 max"""
        if not self.is_authenticated:
            return None

        current_date = datetime.now().strftime("%Y-%m-%d")
        # garminconnect >= 0.3: VO2 max живёт в get_max_metrics(cdate)
        methods_to_try = [
            ('get_max_metrics', lambda: self.client.get_max_metrics(current_date)),
            ('get_vo2_max', lambda: self.client.get_vo2_max()),
        ]

        method_errors = []
        for method_name, method_func in methods_to_try:
            if not hasattr(self.client, method_name):
                continue
            try:
                vo2_data = method_func()
            except Exception as e:
                method_errors.append(f"{method_name}: {e}")
                continue
            if vo2_data:
                self._clear_last_error()
                return self._normalize_vo2_payload(vo2_data)

        if method_errors:
            self._remember_error("vo2_max", f"Ошибка получения VO2 max: {'; '.join(method_errors[:2])}")
        return None

    @staticmethod
    def _normalize_vo2_payload(vo2_data):
        """Привести ответ VO2 к форме {'vo2MaxValue', 'fitnessAge'} для процессора"""
        if isinstance(vo2_data, list):
            vo2_data = vo2_data[0] if vo2_data else None
        if isinstance(vo2_data, dict):
            if vo2_data.get('vo2MaxValue') is not None:
                return vo2_data
            generic = vo2_data.get('generic')
            if isinstance(generic, dict):
                return {
                    'vo2MaxValue': generic.get('vo2MaxPreciseValue') or generic.get('vo2MaxValue'),
                    'fitnessAge': generic.get('fitnessAge'),
                }
        return vo2_data

    def get_training_readiness(self):
        """Получение готовности к тренировке"""
        if not self.is_authenticated:
            return None

        current_date = datetime.now().strftime("%Y-%m-%d")
        if not hasattr(self.client, 'get_training_readiness'):
            return None

        try:
            readiness = self.client.get_training_readiness(current_date)
        except TypeError as date_error:
            # garminconnect < 0.3 exposed this method without cdate.
            try:
                readiness = self.client.get_training_readiness()
            except Exception as legacy_error:
                self._remember_error(
                    "training_readiness",
                    "Ошибка получения readiness: "
                    f"get_training_readiness[with_date]: {date_error}; "
                    f"get_training_readiness[no_args]: {legacy_error}",
                )
                return None
            if readiness:
                self._clear_last_error()
                return self._normalize_readiness_payload(readiness)
            self._clear_last_error()
            return None
        except Exception as e:
            self._remember_error("training_readiness", f"Ошибка получения readiness: get_training_readiness[with_date]: {e}")
            return None

        if readiness:
            self._clear_last_error()
            return self._normalize_readiness_payload(readiness)

        self._clear_last_error()
        return None

    @staticmethod
    def _normalize_readiness_payload(readiness):
        """Ответ readiness в 0.3.x — список записей за день; процессору нужен dict"""
        if isinstance(readiness, list):
            return readiness[0] if readiness and isinstance(readiness[0], dict) else None
        return readiness
    
    def get_comprehensive_daily_data(self, date):
        """Получение всех доступных данных за день одним вызовом"""
        if not self.is_authenticated:
            return {}
        
        date_str = date.strftime("%Y-%m-%d")
        comprehensive_data = {
            'date': date_str,
            'sleep': None,
            'resting_hr': None,
            'daily_summary': None,
            'steps': None,
        }

        # Собираем все данные
        try:
            comprehensive_data['sleep'] = self.get_sleep_data(date)
        except Exception as exc:
            garmin_logger.debug(
                "comprehensive %s unavailable for %s: %s", "sleep", date_str, exc
            )

        try:
            comprehensive_data['resting_hr'] = self.get_resting_heart_rate(date)
        except Exception as exc:
            garmin_logger.debug(
                "comprehensive %s unavailable for %s: %s", "resting_hr", date_str, exc
            )

        try:
            comprehensive_data['daily_summary'] = self.get_daily_summary(date)
        except Exception as exc:
            garmin_logger.debug(
                "comprehensive %s unavailable for %s: %s", "daily_summary", date_str, exc
            )

        try:
            comprehensive_data['steps'] = self.get_daily_steps(date)
        except Exception as exc:
            garmin_logger.debug(
                "comprehensive %s unavailable for %s: %s", "steps", date_str, exc
            )

        return comprehensive_data
    
    def test_garth_connection(self):
        """Return legacy garth diagnostic info and, when possible, live checks."""
        if not self.garth_client:
            return {
                "available": False,
                "mode": "legacy_diagnostic",
                "error": "garth клиент недоступен в окружении",
            }

        return self.garth_client.test_connection()
    
    def get_connection_info(self):
        """Информация о типе подключения"""
        garth_runtime = self.garth_client.get_runtime_info() if self.garth_client else None
        return {
            "authenticated": self.is_authenticated,
            "using_garth": self.use_garth,
            "garth_available": bool(garth_runtime and garth_runtime.get("available")),
            "garth_mode": "legacy_diagnostic",
            "garth_runtime": garth_runtime,
            "auth_error": self.auth_error,
            "auth_error_raw": self.auth_error_raw,
            "auth_error_kind": self.auth_error_kind,
            "last_error": self.last_error,
        }
