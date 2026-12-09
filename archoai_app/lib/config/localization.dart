import '../services/language_service.dart';

abstract class AppStrings {
  String get dashboard;
  String get artifacts;
  String get scanner;
  String get profile;
  
  String get temperature;
  String get humidity;
  String get airQuality;
  String get airTemperature;
  String get airHumidity;
  String get soilTemperature;
  String get soilMoisture;
  String get airSection;
  String get soilSection;
  String get noData;
  String get noSoilSensor;
  
  String get currentReading;
  String get optimalRange;
  String get aboveRecommended;
  String get belowRecommended;
  
  String get trend24h;
  String get safeZone;

  /// Detail chart: fewer than two readings, and the hint below it.
  String get notEnoughData;
  String get notEnoughDataHint;

  /// A metric with no reading in the 24 hours the dashboard loads.
  String get noReadings24h;

  /// Header of the detail chart whose readings go back [span] from now.
  String trendFor(Duration span);

  /// Label of the chart's time axis, [minutes] before now (0 is now).
  String minutesAgo(int minutes);
  String get globalAiChat;
  String get askAi;
  String get dynamicInsight;
  
  String get artifactType;
  String get material;
  String get dimensions;
  String get mm;
  String get era;
  String get purpose;
  String get condition;
  String get cracks;
  String get location;
  String get locationNotSet;
  String get locationFromPhone;
  String get locationUpdateFromPhone;
  String get locationSaved;
  String get locationSaveError;
  String get locationServiceOff;
  String get locationDenied;
  String get locationDeniedForever;
  String get locationTimeout;
  String locationAccuracy(int meters);

  String get average;
  String get peak;
  String get lowest;

  String get account;
  String get settings;
  String get notifications;
  String get language;
  String get storage;
  String get about;
  String get version;
  String get terms;
  String get privacy;
  String get logout;
  String get logoutConfirm;
  String get cancel;
  String get researcher;

  String get addPhoto;
  String get photoUploading;
  String get photoSuccess;
  String get photoError;
  String get changePhoto;

  /// Replacing the photo of an artifact that already has a 3D model.
  String get replaceModelTitle;
  String get replaceModelBody;
  String get replaceModelYes;
  String get replaceModelNo;
  String get photoReplacedModelKept;
  String get photoAndModelReplaced;
  String get photoReplacedModelNotUpdated;

  /// Artifact list that could not be loaded (not the same as an empty list).
  String get artifactsLoadFailed;
  String get retry;

  /// Line under an old SPIKE reading.
  String get noFreshData;

  String get addArtifact;
  String get analyzing;
  String get analysisError;

  /// A Gemini request that took too long; shown instead of an endless wait.
  String get aiNoAnswer;
  String get saveArtifact;

  String get server;
  String get serverCloud;
  String get serverPi;
  String get serverAuto;
  String serverAutoHint(String first, String second);
  String get serverChecking;
  String get serverOnline;
  String get serverOffline;
  String get serverInUse;
  String serverConnected(String name);
  String get serverSwitchFailed;
  String get serverAccountsNote;
  String get serverRetry;
  String serverNoAnswer(String host);


  // Bottom navigation (dashboard, artifacts and profile reuse the getters above)
  String get navAi;

  // Profile
  String get sensorAlerts;
  String get modelsStorage;
  String get legalInfo;
  String get dataProtection;
  String get signOutTitle;
  String get signOutAction;
  String get unknownUser;

  // Dashboard (SPIKE tab)
  String get dataLoadFailed;
  String get noSensorData;
  String get connectDevice;
  String get microclimateSummary;
  String get dataPoints24h;
  String get justNow;
  String updatedMinutesAgo(int minutes);
  String updatedAt(String time);
  String updatedOnAt(String date, String time);

  // BOX tab
  String commandFailed(String error);
  String dataServerNoLink(String error);
  String firebaseNoLink(String error);
  String get noBoxData;
  String get demoChip;
  String get demoSpikeNote;
  String get demoBoxNote;
  String get boxWritesTable;
  String get boxDataLivesOn;
  String boxAppIsOn(String host);

  // Fan control card
  String get fansTitle;
  String get espOffline;
  String fansRunning(int power);
  String get fansOff;
  String get fansOn;
  String get modeAuto;
  String get modeManual;
  String get powerOffShort;
  String get espNeverReported;
  String espLastReply(String time, String mode, String power);
  String espMode(String mode);
  String espModeWaiting(String mode);
  String get autoModeTitle;
  String get autoModeHint;
  String get fansSwitchTitle;
  String get fanPower;
  String get fanCommandNote;

  // Metric detail screen
  String get aiThinking;
  String get acknowledge;
  String get deepAnalysis;
  String get geminiAnalysis;
  String get readyToAnalyze;
  String get minShort;
  String get maxShort;

  // Artifacts screen
  String get mapsOpenFailed;
  String loadErrorSnack(String error);
  String cameraAccessDenied(String detail);
  String get photoFor3d;
  String get scan3dStarting;
  String get model3dCreated;
  String get artifactsEmpty;
  String get photoButton;
  String get addPhotoButton;
  String get model3dButton;
  String get create3dButton;
  String get model3dMaking;
  String get meshGenerating;
  String get modelDownloading;
  String get modelUploadingCloud;
  String modelSavedLocalOnly(String reason);
  String modelCloudUploadFailed(String error);
  String modelNotSaved(String error);
  String scan3dFailed(String error);

  // Angle strip
  String get anglesTitle;

  // AI chat tab
  String get chatTitle;
  String get chatIntro;
  String get chatHint;
  String get chatThinking;

  // Services
  String firebaseTimeout(int seconds, String action);
  String firebaseClientError(String message, String action);
  String firebaseHttpError(int code, String action);
  String firebaseAccessDenied(String action);
  String get serverChangedDuringSignIn;
  String get serverAlreadySwitching;

  // Sign-in and registration
  String get loginTagline;
  String get welcomeBack;
  String get signInToContinue;
  String get emailHint;
  String get passwordHint;
  String get enterEmail;
  String get enterValidEmail;
  String get enterPassword;
  String get enterNewPassword;
  String get passwordTooShort;
  String get signInButton;
  String get noAccountPrompt;
  String get registerLink;
  String get loginFailed;
  String get createAccountButton;
  String get joinArchoai;
  String get createYourAccount;
  String get confirmPasswordHint;
  String get passwordsDontMatch;
  String get haveAccountPrompt;
  String get signInLink;
  String get accountCreatedSignedIn;
  String get accountCreatedCheckEmail;
  String get registrationFailed;

  // 3D model viewer
  String get viewerTitle;
  String get viewerLoading;
  String get viewerNotSaved;
  String get viewerNoSource;
  String get viewerModelMaking;
  String get hintRotate;
  String get hintZoom;
  String get hintPan;
  String get viewerDownloading;
  String get viewerSave;
  String get viewerSaved;
  String get viewerSavedSnack;
  String viewerDownloadFailed(String error);

  String translate(String value);
}

/// Readings that go back this far are labelled as the full 24 hours.
const Duration _almostADay = Duration(hours: 23, minutes: 30);

/// Whole hours and minutes of [span], at least one minute.
(int, int) _hoursMinutes(Duration span) {
  final minutes = span.inMinutes < 1 ? 1 : span.inMinutes;
  return (minutes ~/ 60, minutes % 60);
}

class RuStrings extends AppStrings {
  @override String get dashboard => 'Дашборд';
  @override String get artifacts => 'Артефакты';
  @override String get scanner => 'Сканер';
  @override String get profile => 'Профиль';
  
  @override String get temperature => 'Температура';
  @override String get humidity => 'Влажность';
  @override String get airQuality => 'Качество воздуха';
  @override String get airTemperature => 'Температура воздуха';
  @override String get airHumidity => 'Влажность воздуха';
  @override String get soilTemperature => 'Температура почвы';
  @override String get soilMoisture => 'Влажность почвы';
  @override String get airSection => 'Воздух';
  @override String get soilSection => 'Почва';
  @override String get noData => 'Нет данных';
  @override String get noSoilSensor => 'Датчик почвы не прислал данные';
  
  @override String get currentReading => 'ТЕКУЩИЙ ПОКАЗАТЕЛЬ';
  @override String get optimalRange => 'ОПТИМАЛЬНЫЙ ДИАПАЗОН';
  @override String get aboveRecommended => 'ВЫШЕ НОРМЫ';
  @override String get belowRecommended => 'НИЖЕ НОРМЫ';
  
  @override String get trend24h => 'ТРЕНД ЗА 24 ЧАСА';
  @override String get notEnoughData => 'Мало данных для графика';
  @override String get notEnoughDataHint => 'Для графика нужно хотя бы два показания за 24 часа';
  @override String get noReadings24h => 'Нет показаний за последние 24 часа';
  @override String trendFor(Duration span) {
    if (span >= _almostADay) return trend24h;
    final (h, m) = _hoursMinutes(span);
    return 'ТРЕНД ЗА ${h > 0 ? '$h Ч' : ''}${h > 0 && m > 0 ? ' ' : ''}${m > 0 ? '$m МИН' : ''}';
  }
  @override String minutesAgo(int minutes) {
    if (minutes == 0) return 'СЕЙЧАС';
    final h = minutes ~/ 60, m = minutes % 60;
    return '-${h > 0 ? '$hч' : ''}${h > 0 && m > 0 ? ' ' : ''}${m > 0 ? '$m мин' : ''}';
  }
  @override String get safeZone => 'ЗОНА СОХРАННОСТИ';
  @override String get globalAiChat => 'ЧАТ С ИИ-ЭКСПЕРТОМ';
  @override String get askAi => 'СПРОСИТЬ ИИ-СОВЕТНИКА';
  @override String get dynamicInsight => 'ДИНАМИЧЕСКИЙ АНАЛИЗ ИИ';
  
  @override String get artifactType => 'Тип';
  @override String get material => 'Материал';
  @override String get dimensions => 'Размеры (Д × Ш × В)';
  @override String get mm => 'мм';
  @override String get era => 'Эпоха';
  @override String get purpose => 'Назначение';
  @override String get condition => 'Состояние';
  @override String get cracks => 'Трещины';
  @override String get location => 'Местоположение';
  @override String get locationNotSet => 'не указано';
  @override String get locationFromPhone => 'Определить по телефону';
  @override String get locationUpdateFromPhone => 'Обновить по телефону';
  @override String get locationSaved => 'Местоположение сохранено';
  @override String get locationSaveError => 'Не удалось сохранить местоположение';
  @override String get locationServiceOff => 'Включите геолокацию на телефоне';
  @override String get locationDenied => 'Нет доступа к геолокации';
  @override String get locationDeniedForever => 'Доступ к геолокации запрещён: разрешите его в настройках телефона';
  @override String get locationTimeout => 'Не удалось определить местоположение, попробуйте на улице';
  @override String locationAccuracy(int meters) => '±$meters м';

  @override String get average => 'СРЕДНЕЕ';
  @override String get peak => 'ПИК';
  @override String get lowest => 'НИЗШЕЕ';

  @override String get account => 'АККАУНТ';
  @override String get settings => 'НАСТРОЙКИ';
  @override String get notifications => 'Уведомления';
  @override String get language => 'Язык';
  @override String get storage => 'Хранилище';
  @override String get about => 'О ПРИЛОЖЕНИИ';
  @override String get version => 'Версия';
  @override String get terms => 'Условия использования';
  @override String get privacy => 'Политика конфиденциальности';
  @override String get logout => 'ВЫЙТИ ИЗ СИСТЕМЫ';
  @override String get logoutConfirm => 'Вы уверены, что хотите выйти из системы?';
  @override String get cancel => 'Отмена';
  @override String get researcher => 'ИССЛЕДОВАТЕЛЬ';

  @override String get addPhoto => 'Добавить фото';
  @override String get photoUploading => 'Загрузка фото...';
  @override String get photoSuccess => 'Фото успешно загружено';
  @override String get photoError => 'Ошибка загрузки фото';
  @override String get changePhoto => 'Изменить фото';

  @override String get replaceModelTitle => 'Заменить 3D-модель?';
  @override String get replaceModelBody =>
      'У этого артефакта уже есть 3D-модель. Создать новую по новому фото? '
      'Это потратит один кредит Tripo. Если отказаться, заменится только фото, а модель останется прежней.';
  @override String get replaceModelYes => 'Заменить модель';
  @override String get replaceModelNo => 'Только фото';
  @override String get photoReplacedModelKept => 'Фото заменено, 3D-модель осталась прежней';
  @override String get photoAndModelReplaced => 'Фото и 3D-модель заменены';
  @override String get photoReplacedModelNotUpdated => 'Фото заменено, 3D-модель не обновлена';

  @override String get artifactsLoadFailed => 'Не удалось загрузить артефакты';
  @override String get retry => 'Повторить';

  @override String get noFreshData => 'Нет свежих данных';

  @override String get addArtifact => 'Новый артефакт';
  @override String get analyzing => 'ИИ анализирует артефакт...';
  @override String get analysisError => 'Ошибка ИИ при анализе';
  @override String get aiNoAnswer => 'ИИ не ответил вовремя. Проверьте интернет и повторите запрос.';
  @override String get saveArtifact => 'Сохранить артефакт';

  @override String get server => 'Сервер';
  @override String get serverCloud => 'Облако Supabase';
  @override String get serverPi => 'Raspberry Pi';
  @override String get serverAuto => 'Авто';
  @override String serverAutoHint(String first, String second) => '$first, если доступен, иначе $second';
  @override String get serverChecking => 'Проверка...';
  @override String get serverOnline => 'На связи';
  @override String get serverOffline => 'Нет связи';
  @override String get serverInUse => 'Используется';
  @override String serverConnected(String name) => 'Подключено: $name';
  @override String get serverSwitchFailed => 'Не удалось подключиться к серверу';
  @override String get serverAccountsNote =>
      'У каждого сервера свои аккаунты. Вход на Raspberry Pi выполняет вход и в облако с тем же e-mail и паролем; на самом Pi войдите один раз.';
  @override String get serverRetry => 'Подключиться';
  @override String serverNoAnswer(String host) => 'Сервер $host не отвечает. Проверьте интернет или выберите другой сервер внизу экрана входа.';

  // Bottom navigation (dashboard, artifacts and profile reuse the getters above)
  @override String get navAi => 'ИИ';

  // Profile
  @override String get sensorAlerts => 'Оповещения датчиков';
  @override String get modelsStorage => '3D модели';
  @override String get legalInfo => 'Юридическая информация';
  @override String get dataProtection => 'Защита данных';
  @override String get signOutTitle => 'Выход';
  @override String get signOutAction => 'Выйти';
  @override String get unknownUser => 'Неизвестно';

  // Dashboard (SPIKE tab)
  @override String get dataLoadFailed => 'Ошибка загрузки данных';
  @override String get noSensorData => 'Нет данных с датчиков';
  @override String get connectDevice => 'Подключите устройство ArchoAI';
  @override String get microclimateSummary => 'СВОДКА ПО МИКРОКЛИМАТУ';
  @override String get dataPoints24h => 'Точек данных (24ч)';
  @override String get justNow => 'Только что';
  @override String updatedMinutesAgo(int minutes) => 'Обновлено $minutes мин назад';
  @override String updatedAt(String time) => 'Обновлено в $time';
  @override String updatedOnAt(String date, String time) => 'Обновлено $date в $time';

  // BOX tab
  @override String commandFailed(String error) => 'Не удалось отправить команду: $error';
  @override String dataServerNoLink(String error) => 'Нет связи с сервером данных: $error';
  @override String firebaseNoLink(String error) => 'Нет связи с Firebase: $error';
  @override String get noBoxData => 'Нет данных с ESP32 (Box)';
  @override String get demoChip => 'ДЕМО';
  @override String get demoSpikeNote => 'Пример значений: SPIKE сейчас не передаёт данные';
  @override String get demoBoxNote => 'Пример значений: Box сейчас не передаёт данные';
  @override String get boxWritesTable => 'ESP32 пишет показания в таблицу box_data';
  @override String get boxDataLivesOn => 'Данные Box хранятся на сервере, к которому подключена коробка';
  @override String boxAppIsOn(String host) => ' (сейчас приложение на: $host)';

  // Fan control card
  @override String get fansTitle => 'ВЕНТИЛЯТОРЫ';
  @override String get espOffline => 'ESP32 не на связи';
  @override String fansRunning(int power) => 'Работают · $power%';
  @override String get fansOff => 'Выключены';
  @override String get fansOn => 'Включены';
  @override String get modeAuto => 'авто';
  @override String get modeManual => 'ручной';
  @override String get powerOffShort => 'выкл';
  @override String get espNeverReported => 'ESP32 ещё ни разу не прислал состояние';
  @override String espLastReply(String time, String mode, String power) => 'Последний ответ в $time: $mode, $power. Проверьте питание и Wi-Fi ESP32.';
  @override String espMode(String mode) => 'Режим ESP32: $mode';
  @override String espModeWaiting(String mode) => 'Режим ESP32: $mode · ждём, пока ESP32 примет команду';
  @override String get autoModeTitle => 'Авторежим';
  @override String get autoModeHint => 'ESP32 управляет по своему датчику';
  @override String get fansSwitchTitle => 'Вентиляторы';
  @override String get fanPower => 'Мощность';
  @override String get fanCommandNote => 'Команда применится, когда ESP32 прочитает её из Firebase (несколько секунд).';

  // Metric detail screen
  @override String get aiThinking => 'Медитация ИИ...';
  @override String get acknowledge => 'ПРИНЯТО';
  @override String get deepAnalysis => 'Глубокий анализ сохранности';
  @override String get geminiAnalysis => 'Анализ Gemini';
  @override String get readyToAnalyze => 'Готов к анализу...';
  // The chart captions stay MIN / MAX in Russian too (an existing test asserts them).
  @override String get minShort => 'MIN';
  @override String get maxShort => 'MAX';

  // Artifacts screen
  @override String get mapsOpenFailed => 'Не удалось открыть карты';
  @override String loadErrorSnack(String error) => 'Ошибка загрузки: $error';
  @override String cameraAccessDenied(String detail) => 'Нет доступа к камере/фото: $detail';
  @override String get photoFor3d => 'Фото для 3D модели';
  @override String get scan3dStarting => 'Запуск 3D-сканирования...';
  @override String get model3dCreated => '3D модель успешно создана!';
  @override String get artifactsEmpty => 'На этом сервере пока нет артефактов.\nОтсканируйте находку сканером или нажмите кнопку с камерой, чтобы добавить первую.';
  @override String get photoButton => 'ФОТО ';
  @override String get addPhotoButton => 'ДОБАВИТЬ ФОТО';
  @override String get model3dButton => '3D МОДЕЛЬ ';
  @override String get create3dButton => 'СОЗДАТЬ 3D';
  @override String get model3dMaking => '3D-МОДЕЛЬ ГОТОВИТСЯ';
  @override String get meshGenerating => 'Создание 3D-сетки...';
  @override String get modelDownloading => 'Скачивание 3D-модели...';
  @override String get modelUploadingCloud => 'Отправка 3D-модели в облако...';
  @override String modelSavedLocalOnly(String reason) => 'Модель сохранена только на этом устройстве. $reason';
  @override String modelCloudUploadFailed(String error) => 'Модель сохранена только на этом устройстве: не удалось загрузить в облако ($error).';
  @override String modelNotSaved(String error) => '3D-модель готова, но её не удалось сохранить на устройстве: $error. Откройте артефакт и нажмите «Сохранить на устройство».';
  @override String scan3dFailed(String error) => 'Ошибка 3D-сканирования: $error';

  // Angle strip
  @override String get anglesTitle => 'Ракурсы';

  // AI chat tab
  @override String get chatTitle => 'ArchoAI Помощник';
  @override String get chatIntro => 'Спросите меня о состоянии коллекции, параметрах климата или рекомендациях по реставрации.';
  @override String get chatHint => 'Спросите ИИ об артефактах...';
  @override String get chatThinking => 'ИИ анализирует базу данных...';

  // Services
  @override String firebaseTimeout(int seconds, String action) => 'Firebase не ответил за $seconds с ($action)';
  @override String firebaseClientError(String message, String action) => 'Firebase: $message ($action)';
  @override String firebaseHttpError(int code, String action) => 'Firebase: HTTP $code ($action)';
  @override String firebaseAccessDenied(String action) => 'Firebase отклонил доступ ($action): проверьте правила базы данных';
  @override String get serverChangedDuringSignIn => 'Сервер был изменён во время входа - войдите ещё раз.';
  @override String get serverAlreadySwitching => 'Сервер уже переключается.';

  // Sign-in and registration
  @override String get loginTagline => 'АНАЛИЗ АРХЕОЛОГИЧЕСКИХ АРТЕФАКТОВ';
  @override String get welcomeBack => 'С ВОЗВРАЩЕНИЕМ';
  @override String get signInToContinue => 'Войдите, чтобы продолжить';
  @override String get emailHint => 'Адрес электронной почты';
  @override String get passwordHint => 'Пароль';
  @override String get enterEmail => 'Введите e-mail';
  @override String get enterValidEmail => 'Введите корректный e-mail';
  @override String get enterPassword => 'Введите пароль';
  @override String get enterNewPassword => 'Придумайте пароль';
  @override String get passwordTooShort => 'Пароль должен быть не короче 6 символов';
  @override String get signInButton => 'ВОЙТИ';
  @override String get noAccountPrompt => 'Нет аккаунта? ';
  @override String get registerLink => 'Зарегистрироваться';
  @override String get loginFailed => 'Не удалось войти';
  @override String get createAccountButton => 'СОЗДАТЬ АККАУНТ';
  @override String get joinArchoai => 'ПРИСОЕДИНЯЙТЕСЬ К ARCHOAI';
  @override String get createYourAccount => 'Создайте аккаунт';
  @override String get confirmPasswordHint => 'Повторите пароль';
  @override String get passwordsDontMatch => 'Пароли не совпадают';
  @override String get haveAccountPrompt => 'Уже есть аккаунт? ';
  @override String get signInLink => 'Войти';
  @override String get accountCreatedSignedIn => 'Аккаунт создан! Вы вошли в систему.';
  @override String get accountCreatedCheckEmail => 'Аккаунт создан! Проверьте почту для подтверждения.';
  @override String get registrationFailed => 'Не удалось зарегистрироваться';

  // 3D model viewer
  @override String get viewerTitle => 'ПРОСМОТР 3D-МОДЕЛИ';
  @override String get viewerLoading => 'ЗАГРУЗКА 3D...';
  @override String get viewerNotSaved => 'Модель ещё не сохранена на этом устройстве.\nНажмите «СОХРАНИТЬ НА УСТРОЙСТВО», чтобы загрузить её.';
  @override String get viewerNoSource => 'Источник модели не найден';
  @override String get viewerModelMaking => 'Сканер создаёт 3D-модель. Она появится здесь сама.';
  @override String get hintRotate => 'Вращение';
  @override String get hintZoom => 'Масштаб';
  @override String get hintPan => 'Сдвиг';
  @override String get viewerDownloading => 'ЗАГРУЗКА...';
  @override String get viewerSave => 'СОХРАНИТЬ НА УСТРОЙСТВО';
  @override String get viewerSaved => 'СОХРАНЕНО НА УСТРОЙСТВЕ';
  @override String get viewerSavedSnack => 'Модель сохранена на устройстве';
  @override String viewerDownloadFailed(String error) => 'Не удалось загрузить: $error';

  @override
  String translate(String value) {
    final map = {
      'Ceramics': 'Керамика',
      'Clay': 'Глина',
      'Glass': 'Стекло',
      'Metal': 'Металл',
      'Gold': 'Золото',
      'Stone': 'Камень',
      'Unknown': 'Неизвестно',
      'Good': 'Хорошее',
      'Fair': 'Удовлетворительное',
      'Poor': 'Плохое',
      'Stable': 'Стабильное',
      'Broken': 'Повреждено',
      'Critical': 'Критическое',
      'Not analyzed': 'Не проанализировано',
      'Storage': 'Хранилище',
      'Exhibition': 'Выставка',
      'Restoration': 'Реставрация',
      'Camera': 'Камера',
      'Gallery': 'Галерея',
    };
    return map[value] ?? value;
  }
}

class EnStrings extends AppStrings {
  @override String get dashboard => 'Dashboard';
  @override String get artifacts => 'Artifacts';
  @override String get scanner => 'Scanner';
  @override String get profile => 'Profile';
  
  @override String get temperature => 'Temperature';
  @override String get humidity => 'Humidity';
  @override String get airQuality => 'Air Quality';
  @override String get airTemperature => 'Air Temperature';
  @override String get airHumidity => 'Air Humidity';
  @override String get soilTemperature => 'Soil Temperature';
  @override String get soilMoisture => 'Soil Moisture';
  @override String get airSection => 'Air';
  @override String get soilSection => 'Soil';
  @override String get noData => 'No data';
  @override String get noSoilSensor => 'The soil sensor has not sent data';
  
  @override String get currentReading => 'CURRENT READING';
  @override String get optimalRange => 'OPTIMAL RANGE';
  @override String get aboveRecommended => 'ABOVE NORMAL';
  @override String get belowRecommended => 'BELOW NORMAL';
  
  @override String get trend24h => '24H TREND';
  @override String get notEnoughData => 'Not enough data for a chart';
  @override String get notEnoughDataHint => 'A chart needs at least two readings in 24 hours';
  @override String get noReadings24h => 'No readings in the last 24 hours';
  @override String trendFor(Duration span) {
    if (span >= _almostADay) return trend24h;
    final (h, m) = _hoursMinutes(span);
    return '${h > 0 ? '${h}H' : ''}${h > 0 && m > 0 ? ' ' : ''}${m > 0 ? '$m MIN' : ''} TREND';
  }
  @override String minutesAgo(int minutes) {
    if (minutes == 0) return 'NOW';
    final h = minutes ~/ 60, m = minutes % 60;
    return '-${h > 0 ? '${h}h' : ''}${h > 0 && m > 0 ? ' ' : ''}${m > 0 ? '$m min' : ''}';
  }
  @override String get safeZone => 'PRESERVATION ZONE';
  @override String get globalAiChat => 'AI EXPERT CHAT';
  @override String get askAi => 'ASK AI ADVISOR';
  @override String get dynamicInsight => 'AI DYNAMIC ANALYSIS';
  
  @override String get artifactType => 'Type';
  @override String get material => 'Material';
  @override String get dimensions => 'Size (L × W × H)';
  @override String get mm => 'mm';
  @override String get era => 'Era';
  @override String get purpose => 'Purpose';
  @override String get condition => 'Condition';
  @override String get cracks => 'Cracks';
  @override String get location => 'Location';
  @override String get locationNotSet => 'not set';
  @override String get locationFromPhone => 'Use phone location';
  @override String get locationUpdateFromPhone => 'Update from phone';
  @override String get locationSaved => 'Location saved';
  @override String get locationSaveError => 'Could not save the location';
  @override String get locationServiceOff => 'Turn on location services on the phone';
  @override String get locationDenied => 'Location permission denied';
  @override String get locationDeniedForever => 'Location access is blocked: allow it in the phone settings';
  @override String get locationTimeout => 'Could not get a location fix, try outdoors';
  @override String locationAccuracy(int meters) => '±$meters m';

  @override String get average => 'AVERAGE';
  @override String get peak => 'PEAK';
  @override String get lowest => 'LOWEST';

  @override String get account => 'ACCOUNT';
  @override String get settings => 'SETTINGS';
  @override String get notifications => 'Notifications';
  @override String get language => 'Language';
  @override String get storage => 'Storage';
  @override String get about => 'ABOUT APP';
  @override String get version => 'Version';
  @override String get terms => 'Terms of Use';
  @override String get privacy => 'Privacy Policy';
  @override String get logout => 'SIGN OUT';
  @override String get logoutConfirm => 'Are you sure you want to sign out?';
  @override String get cancel => 'Cancel';
  @override String get researcher => 'RESEARCHER';

  @override String get addPhoto => 'Add Photo';
  @override String get photoUploading => 'Uploading photo...';
  @override String get photoSuccess => 'Photo uploaded successfully';
  @override String get photoError => 'Photo upload error';
  @override String get changePhoto => 'Change Photo';

  @override String get replaceModelTitle => 'Replace the 3D model?';
  @override String get replaceModelBody =>
      'This artifact already has a 3D model. Create a new one from the new photo? '
      'It uses one Tripo credit. If you decline, only the photo is replaced and the model stays as it is.';
  @override String get replaceModelYes => 'Replace the model';
  @override String get replaceModelNo => 'Photo only';
  @override String get photoReplacedModelKept => 'Photo replaced, the 3D model was kept';
  @override String get photoAndModelReplaced => 'Photo and 3D model replaced';
  @override String get photoReplacedModelNotUpdated => 'Photo replaced, the 3D model was not updated';

  @override String get artifactsLoadFailed => 'Could not load the artifacts';
  @override String get retry => 'Retry';

  @override String get noFreshData => 'No fresh data';

  @override String get addArtifact => 'New Artifact';
  @override String get analyzing => 'AI analyzing artifact...';
  @override String get analysisError => 'AI analysis error';
  @override String get aiNoAnswer => 'The AI did not answer in time. Check the internet connection and try again.';
  @override String get saveArtifact => 'Save Artifact';

  @override String get server => 'Server';
  @override String get serverCloud => 'Supabase Cloud';
  @override String get serverPi => 'Raspberry Pi';
  @override String get serverAuto => 'Auto';
  @override String serverAutoHint(String first, String second) => '$first when reachable, otherwise $second';
  @override String get serverChecking => 'Checking...';
  @override String get serverOnline => 'Online';
  @override String get serverOffline => 'Offline';
  @override String get serverInUse => 'In use';
  @override String serverConnected(String name) => 'Connected: $name';
  @override String get serverSwitchFailed => 'Could not connect to the server';
  @override String get serverAccountsNote =>
      'Each server has its own accounts. Signing in on the Raspberry Pi also signs you in on the cloud with the same e-mail and password; on the Pi itself, sign in once.';
  @override String get serverRetry => 'Connect';
  @override String serverNoAnswer(String host) => 'Server $host does not answer. Check the internet connection or pick another server at the bottom of the sign-in screen.';


  // Bottom navigation (dashboard, artifacts and profile reuse the getters above)
  @override String get navAi => 'AI';

  // Profile
  @override String get sensorAlerts => 'Sensor alerts';
  @override String get modelsStorage => '3D models';
  @override String get legalInfo => 'Legal info';
  @override String get dataProtection => 'Data protection';
  @override String get signOutTitle => 'Sign Out';
  @override String get signOutAction => 'Sign Out';
  @override String get unknownUser => 'Unknown';

  // Dashboard (SPIKE tab)
  @override String get dataLoadFailed => 'Could not load the data';
  @override String get noSensorData => 'No sensor data';
  @override String get connectDevice => 'Connect an ArchoAI device';
  @override String get microclimateSummary => 'MICROCLIMATE SUMMARY';
  @override String get dataPoints24h => 'Data points (24h)';
  @override String get justNow => 'Just now';
  @override String updatedMinutesAgo(int minutes) => 'Updated $minutes min ago';
  @override String updatedAt(String time) => 'Updated at $time';
  @override String updatedOnAt(String date, String time) => 'Updated $date at $time';

  // BOX tab
  @override String commandFailed(String error) => 'Could not send the command: $error';
  @override String dataServerNoLink(String error) => 'No connection to the data server: $error';
  @override String firebaseNoLink(String error) => 'No connection to Firebase: $error';
  @override String get noBoxData => 'No data from the ESP32 (Box)';
  @override String get demoChip => 'DEMO';
  @override String get demoSpikeNote => 'Example values: the SPIKE sends no data right now';
  @override String get demoBoxNote => 'Example values: the Box sends no data right now';
  @override String get boxWritesTable => 'The ESP32 writes its readings to the box_data table';
  @override String get boxDataLivesOn => 'Box data is stored on the server the box is connected to';
  @override String boxAppIsOn(String host) => ' (the app is now on: $host)';

  // Fan control card
  @override String get fansTitle => 'FANS';
  @override String get espOffline => 'ESP32 is offline';
  @override String fansRunning(int power) => 'Running · $power%';
  @override String get fansOff => 'Off';
  @override String get fansOn => 'On';
  @override String get modeAuto => 'auto';
  @override String get modeManual => 'manual';
  @override String get powerOffShort => 'off';
  @override String get espNeverReported => 'The ESP32 has not reported its state yet';
  @override String espLastReply(String time, String mode, String power) => 'Last reply at $time: $mode, $power. Check the ESP32 power and Wi-Fi.';
  @override String espMode(String mode) => 'ESP32 mode: $mode';
  @override String espModeWaiting(String mode) => 'ESP32 mode: $mode · waiting for the ESP32 to take the command';
  @override String get autoModeTitle => 'Auto mode';
  @override String get autoModeHint => 'The ESP32 controls the fans with its own sensor';
  @override String get fansSwitchTitle => 'Fans';
  @override String get fanPower => 'Power';
  @override String get fanCommandNote => 'The command is applied when the ESP32 reads it from Firebase (a few seconds).';

  // Metric detail screen
  @override String get aiThinking => 'The AI is thinking...';
  @override String get acknowledge => 'GOT IT';
  @override String get deepAnalysis => 'Deep preservation analysis';
  @override String get geminiAnalysis => 'Gemini analysis';
  @override String get readyToAnalyze => 'Ready to analyze...';
  @override String get minShort => 'MIN';
  @override String get maxShort => 'MAX';

  // Artifacts screen
  @override String get mapsOpenFailed => 'Could not open the maps app';
  @override String loadErrorSnack(String error) => 'Load error: $error';
  @override String cameraAccessDenied(String detail) => 'No access to the camera or photos: $detail';
  @override String get photoFor3d => 'Photo for the 3D model';
  @override String get scan3dStarting => 'Starting the 3D scan...';
  @override String get model3dCreated => '3D model created!';
  @override String get artifactsEmpty => 'There are no artifacts on this server yet.\nScan a find with the scanner or tap the camera button to add the first one.';
  @override String get photoButton => 'PHOTO ';
  @override String get addPhotoButton => 'ADD PHOTO';
  @override String get model3dButton => '3D MODEL ';
  @override String get create3dButton => 'CREATE 3D';
  @override String get model3dMaking => '3D MODEL IN PROGRESS';
  @override String get meshGenerating => 'Generating the 3D mesh...';
  @override String get modelDownloading => 'Downloading the 3D model...';
  @override String get modelUploadingCloud => 'Uploading the 3D model to the cloud...';
  @override String modelSavedLocalOnly(String reason) => 'The model is saved on this device only. $reason';
  @override String modelCloudUploadFailed(String error) => 'The model is saved on this device only: cloud upload failed ($error).';
  @override String modelNotSaved(String error) => 'The 3D model is ready but could not be saved to the device: $error. Open the artifact and tap "Save to device".';
  @override String scan3dFailed(String error) => '3D scan failed: $error';

  // Angle strip
  @override String get anglesTitle => 'Angles';

  // AI chat tab
  @override String get chatTitle => 'ArchoAI Assistant';
  @override String get chatIntro => 'Ask me about the state of the collection, the climate readings or restoration advice.';
  @override String get chatHint => 'Ask the AI about artifacts...';
  @override String get chatThinking => 'The AI is checking the database...';

  // Services
  @override String firebaseTimeout(int seconds, String action) => 'Firebase did not answer in $seconds s ($action)';
  @override String firebaseClientError(String message, String action) => 'Firebase: $message ($action)';
  @override String firebaseHttpError(int code, String action) => 'Firebase: HTTP $code ($action)';
  @override String firebaseAccessDenied(String action) => 'Firebase refused access ($action): check the database rules';
  @override String get serverChangedDuringSignIn => 'The server was changed during sign-in - sign in again.';
  @override String get serverAlreadySwitching => 'The server is already being switched.';

  // Sign-in and registration
  @override String get loginTagline => 'ARCHAEOLOGICAL ARTIFACT ANALYSIS';
  @override String get welcomeBack => 'WELCOME BACK';
  @override String get signInToContinue => 'Sign in to continue';
  @override String get emailHint => 'Email address';
  @override String get passwordHint => 'Password';
  @override String get enterEmail => 'Please enter your email';
  @override String get enterValidEmail => 'Please enter a valid email';
  @override String get enterPassword => 'Please enter your password';
  @override String get enterNewPassword => 'Please enter a password';
  @override String get passwordTooShort => 'Password must be at least 6 characters';
  @override String get signInButton => 'SIGN IN';
  @override String get noAccountPrompt => 'Don\'t have an account? ';
  @override String get registerLink => 'Register';
  @override String get loginFailed => 'Login failed';
  @override String get createAccountButton => 'CREATE ACCOUNT';
  @override String get joinArchoai => 'JOIN ARCHOAI';
  @override String get createYourAccount => 'Create your account';
  @override String get confirmPasswordHint => 'Confirm password';
  @override String get passwordsDontMatch => 'Passwords do not match';
  @override String get haveAccountPrompt => 'Already have an account? ';
  @override String get signInLink => 'Sign in';
  @override String get accountCreatedSignedIn => 'Account created! You are signed in.';
  @override String get accountCreatedCheckEmail => 'Account created! Check your email for verification.';
  @override String get registrationFailed => 'Registration failed';

  // 3D model viewer
  @override String get viewerTitle => '3D MODEL VIEWER';
  @override String get viewerLoading => 'LOADING 3D VIEW...';
  @override String get viewerNotSaved => 'The model is not saved on this device yet.\nTap SAVE TO DEVICE to fetch it.';
  @override String get viewerNoSource => 'Model source is missing';
  @override String get viewerModelMaking => 'The scanner is making the 3D model. It appears here by itself.';
  @override String get hintRotate => 'Rotate';
  @override String get hintZoom => 'Zoom';
  @override String get hintPan => 'Pan';
  @override String get viewerDownloading => 'DOWNLOADING...';
  @override String get viewerSave => 'SAVE TO DEVICE';
  @override String get viewerSaved => 'SAVED TO DEVICE';
  @override String get viewerSavedSnack => 'Model saved to device';
  @override String viewerDownloadFailed(String error) => 'Download failed: $error';

  @override
  String translate(String value) => value; // Already English
}

class S {
  static AppStrings get current => LanguageService.instance.isRussian ? RuStrings() : EnStrings();
}

// Keep the old RU class as a bridge for now, but redirecting to S.current
class RU {
  static String get dashboard => S.current.dashboard;
  static String get artifacts => S.current.artifacts;
  static String get scanner => S.current.scanner;
  static String get profile => S.current.profile;
  static String get temperature => S.current.temperature;
  static String get humidity => S.current.humidity;
  static String get airQuality => S.current.airQuality;
  static String get airTemperature => S.current.airTemperature;
  static String get airHumidity => S.current.airHumidity;
  static String get soilTemperature => S.current.soilTemperature;
  static String get soilMoisture => S.current.soilMoisture;
  static String get currentReading => S.current.currentReading;
  static String get optimalRange => S.current.optimalRange;
  static String get aboveRecommended => S.current.aboveRecommended;
  static String get belowRecommended => S.current.belowRecommended;
  static String get trend24h => S.current.trend24h;
  static String get safeZone => S.current.safeZone;
  static String get globalAiChat => S.current.globalAiChat;
  static String get askAi => S.current.askAi;
  static String get dynamicInsight => S.current.dynamicInsight;
  static String get artifactType => S.current.artifactType;
  static String get material => S.current.material;
  static String get era => S.current.era;
  static String get purpose => S.current.purpose;
  static String get condition => S.current.condition;
  static String get cracks => S.current.cracks;
  static String get average => S.current.average;
  static String get peak => S.current.peak;
  static String get lowest => S.current.lowest;

  static String translate(String value) => S.current.translate(value);
}
