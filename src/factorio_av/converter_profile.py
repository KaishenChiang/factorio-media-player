"""The single, versioned product profile. No dependency on experiment directories."""
import hashlib
import json
from importlib.resources import files
import numpy as np
from scipy.ndimage import gaussian_filter

PROFILE = json.loads(files('factorio_av').joinpath('profiles/j3_k3_v1.json').read_text(encoding='utf-8'))
PROFILE_SHA = hashlib.sha256(json.dumps(PROFILE, sort_keys=True).encode()).hexdigest()
AUDIO_PROFILE = {key: PROFILE[key] for key in ('warmup_ticks', 'tail_ticks', 'depth', 'input_gain')}
AUDIO_PROFILE_SHA = hashlib.sha256(json.dumps(AUDIO_PROFILE, sort_keys=True).encode()).hexdigest()
RESOLUTIONS = {'160x90': (160, 90), '128x72': (128, 72), '96x54': (96, 54)}
VIDEO_ENCODINGS = PROFILE['video_encodings']
DEFAULT_VIDEO_COLOR = PROFILE['default_video_color']

def video_encoding(color=None):
    color = color or DEFAULT_VIDEO_COLOR
    if color not in VIDEO_ENCODINGS:
        raise ValueError('Unsupported video color depth')
    return color, VIDEO_ENCODINGS[color]

def process_picture(frames):
    """J3 processing, spatial only. Calling in batches gives identical pixels."""
    a = np.asarray(frames, np.float32) / 255
    blurred = gaussian_filter(a, sigma=(0, PROFILE['spatial_sigma'], PROFILE['spatial_sigma'], 0))
    sharpened = np.clip(a + PROFILE['sharpness'] * (a - blurred), 0, 1)
    enhanced = calibrate(np.rint(sharpened * 255).astype(np.uint8), PROFILE['gamma'], PROFILE['saturation'])
    return compensate(enhanced, PROFILE['black_rgb'], PROFILE['primary_response_matrix'], PROFILE['compensation'])

def calibrate(values,gamma=1.,saturation=1.):
    if gamma<=0 or saturation<0:raise ValueError('Invalid calibration parameters')
    a=np.asarray(values,np.float32)/255;mx=a.max(axis=-1,keepdims=True)
    saturated=np.maximum(0,mx-(mx-a)*saturation)
    result=saturated*np.maximum(mx,1/255)**(gamma-1)
    return np.clip(np.rint(result*255),0,255).astype(np.uint8)

def compensate(frames,black,matrix,strength=.45):
    if not 0<=strength<=1:raise ValueError('Compensation strength must be 0..1')
    a=np.asarray(frames,np.float32)/255
    b=np.asarray(black,float);m=np.asarray(matrix,float)
    if m.shape!=(3,3)or np.linalg.cond(m)>20:raise ValueError('Unusable calibration matrix')
    weights=np.array([.2126,.7152,.0722])
    # Define a neutral reference of the same average black and white signal range.
    span=m@np.ones(3);neutral_black=float(b@weights);neutral_span=float(span@weights)
    ideal=neutral_black+neutral_span*a
    inverse=(ideal-b)@np.linalg.inv(m).T
    # Correct only part of the measured cast, less in dark areas, preserve true black.
    visibility=np.sqrt(a.max(axis=-1,keepdims=True))
    candidate=a+strength*visibility*(inverse-a)
    return np.clip(np.rint(candidate*255),0,255).astype(np.uint8)
