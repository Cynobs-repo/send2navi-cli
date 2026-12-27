from .protocol import fields, field_value

# Garmin Drive, libgecko.so, proto::device::FeatureInfo_Feature
NAMES = {0: 'Unknown',
 1: 'Alexa',
 2: 'AlexaCalling',
 3: 'OkGarminOffboardAsr',
 4: 'OkGarminCalling',
 5: 'ContactNavigation',
 6: 'SavedPlacesNavigation',
 7: 'ContactSyncWithDevice',
 8: 'WhereTo',
 9: 'SPL',
 10: 'SplitLargeSplMessage',
 11: 'DeviceMediaPlayer',
 12: 'SSO',
 13: 'SmartNotifications',
 14: 'RouteSearch',
 15: 'TextSearch',
 16: 'PositionInjection',
 17: 'OffboardRouting',
 18: 'GPXSharing',
 19: 'DebugLogs',
 20: 'ProfessionalDriver',
 21: 'Tts',
 22: 'NavigationStatus',
 23: 'LargeFileTransfer',
 24: 'CameraJson',
 25: 'OkGarminOnboardAsr',
 26: 'TruckStopLoyaltyInfo',
 27: 'AppInstallationCheck',
 28: 'LiveHealthMetrics',
 29: 'HealthMetricsDisplayStatus',
 30: 'BreakPlannerSync',
 31: 'WellnessSuggestions',
 32: 'HandsFreeCalling',
 33: 'HeadsetAsr',
 34: 'VehicleProfileSync',
 35: 'CurrentConnectedApp',
 36: 'SupportsMobileGroupRide',
 37: 'AvoidanceSync',
 38: 'PhoneCallRequestForwarding',
 39: 'BirdsEyeDirect',
 40: 'GarminVault',
 41: 'Wifi2G',
 42: 'Wifi5G',
 43: 'CurrentTime',
 44: 'VideosSaved',
 45: 'MotorcycleGreatRides',
 46: 'RequestLocation',
 47: 'SpeedTest',
 48: 'RequestAvalancheReport',
 49: 'Wpa3',
 50: 'supportsUpdatesOverBT',
 51: 'OutdoorMapsPlus',
 52: 'LivestreamSolo',
 53: 'BluetoothPairingModeRequests',
 54: 'SupportedDevicesRequests',
 55: 'OffroadGreatRides',
 56: 'Roadbooks',
 57: 'IntraRefresh',
 58: 'InReach',
 59: 'Messenger',
 60: 'CatalystPerformance',
 61: 'SoftwareUnlock',
 62: 'NaviCompSharePoi',
 200: 'Explore',
 201: 'TruckParkingEU',
 202: 'FourSquare',
 203: 'DeviceGarminSsoCredentials'}

def extract(raw):
    if len(raw)<4 or int.from_bytes(raw[:4], 'little') != len(raw)-4:
        raise ValueError('Ein einzelner vollständiger Frame mit Längenpräfix wird benötigt.')
    envelope = list(fields(raw[4:]))
    info = field_value(envelope, 100, 2)
    if info is None or field_value(envelope,1,0) != 1:
        raise ValueError('Keine DeviceInfo-Antwort für Anfrage 1.')
    codes = set()
    for n,w,data in fields(info):
        if n != 22:
            continue
        if w != 2:
            raise ValueError('Unerwartetes Format in Info-Feld 22.')
        code = field_value(fields(data), 1, 0)
        if code is None:
            raise ValueError('FeatureInfo ohne Kennung.')
        codes.add(code)
    return codes


