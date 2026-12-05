import os
import cv2
import torch
import numpy as np
import math
from PIL import Image
from io import BytesIO
import torchvision.transforms as transforms
from scipy.spatial import distance as dist
from imutils import perspective
import imutils

from .models.deepcrack_model import DeepCrackModel


class ImageDecodeError(ValueError):
    """The uploaded bytes are not a decodable image."""


class ImageTooLargeError(ValueError):
    """The uploaded image has more pixels than the Pi can decode safely."""


# A 13 MP photo of the OAK-D is 13e6 pixels: 50 MP leaves room, a decompression bomb (a small file
# that decodes to gigabytes) is far above it.
MAX_IMAGE_PIXELS = 50_000_000


def check_image_size(width, height):
    """Raises ImageTooLargeError above MAX_IMAGE_PIXELS."""
    if width * height > MAX_IMAGE_PIXELS:
        raise ImageTooLargeError(f"{width} x {height} pixels is more than {MAX_IMAGE_PIXELS // 1_000_000} MP")


def check_upload_size(data):
    """Reads only the header of an image (Pillow) and refuses a huge picture before cv2.imdecode
    allocates it. Bytes that Pillow cannot read are left to the decoder (it answers 415)."""
    try:
        size = Image.open(BytesIO(data)).size
    except Image.DecompressionBombError as exc:
        raise ImageTooLargeError(str(exc)) from None
    except Exception:
        return
    check_image_size(*size)


# --- БЕЗОПАСНЫЙ ИСПРАВЛЕННЫЙ АЛГОРИТМ РАЗМЕТКИ КОНТУРОВ ---

def midpoint(ptA, ptB):
    return ((ptA[0] + ptB[0]) * 0.5, (ptA[1] + ptB[1]) * 0.5)

def extract_bboxes(fused):
    mask = cv2.cvtColor(fused, cv2.COLOR_BGR2GRAY)
    mask[mask < 40] = 0
    mask[mask >= 40] = 1
    mask = mask[:, :, np.newaxis]  # the map's own size: 256, or 512 for the turntable (scan_views.CRACK_SIZE)
    boxes = np.zeros([mask.shape[-1], 4], dtype=np.int32)
    for i in range(mask.shape[-1]):
        m = mask[:, :, i]
        horizontal_indicies = np.where(np.any(m, axis=0))[0]
        vertical_indicies = np.where(np.any(m, axis=1))[0]
        if horizontal_indicies.shape[0]:
            x1, x2 = horizontal_indicies[[0, -1]]
            y1, y2 = vertical_indicies[[0, -1]]
            x2 += 1
            y2 += 1
        else:
            x1, x2, y1, y2 = 0, 0, 0, 0
        boxes[i] = np.array([y1, x1, y2, x2])
    return boxes.astype(np.int32)

def getContours(npImage, overlay_img, realHeight, realWidth, unit, confidence, angle_th=30):
    image = npImage.copy()
    imgHeight = image.shape[0]
    imgWidth = image.shape[1]

    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (3, 3), 0)
    
    edged = cv2.Canny(gray, 50, 80)
    edged = cv2.dilate(edged, None, iterations=1)
    edged = cv2.erode(edged, None, iterations=1)
    
    cnts = cv2.findContours(edged.copy(), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cnts = imutils.grab_contours(cnts)
    
    if not cnts or len(cnts) == 0:
        return overlay_img

    # the main crack is the one measured: the one with the longest outline (they were sorted left to
    # right, and only the left-most crack was measured)
    cnts = sorted(cnts, key=lambda c: cv2.arcLength(c, True), reverse=True)

    pixelsPerMetricHeight = realHeight/imgHeight
    pixelsPerMetricWidth = realWidth/imgWidth
    
    try:
        bboxes = extract_bboxes(npImage)
        if len(bboxes) > 0:
            y1, x1, y2, x2 = bboxes[0]
            cv2.rectangle(overlay_img,(x1,y1),(x2, y2),(0,255,0),2)
    except Exception:
        x1, y1 = 10, 20

    for c in cnts:
        if cv2.contourArea(c) < 100:
            continue
        orig = overlay_img.copy()
        box = cv2.minAreaRect(c)
        box = cv2.boxPoints(box)
        box = np.array(box, dtype="int")
        box = perspective.order_points(box)

        (tl, tr, br, bl) = box
        (tltrX, tltrY) = midpoint(tl, tr)
        (blbrX, blbrY) = midpoint(bl, br)
        (tlblX, tlblY) = midpoint(tl, bl)
        (trbrX, trbrY) = midpoint(tr, br)

        # the crack runs along the long sides of its box, between the middles of its short sides (the
        # left and right middles were taken: at one height for a horizontal crack, so always 'V')
        if dist.euclidean(tl, tr) >= dist.euclidean(tl, bl):
            ends = [(tlblX, tlblY), (trbrX, trbrY)]
        else:
            ends = [(tltrX, tltrY), (blbrX, blbrY)]
        (P1, P2) = sorted(ends, key=lambda p: p[0])
        cv2.line(orig, (int(P1[0]), int(P1[1])), (int(P2[0]), int(P2[1])), (255, 0, 0), 1)
        # the angle is written where it always was: below the higher of the box's left and right middles
        top_p = min([(int(tlblX), int(tlblY)), (int(trbrX), int(trbrY))], key=lambda x : x[1])

        # ЗАЩИТА №1: Блокировка деления на ноль при вертикальных трещинах
        slope = (P1[1] - P2[1]) / (P2[0] - P1[0]) if P2[0] != P1[0] else 0

        cat = ''
        # the angle between the crack and the horizontal, 0..90 degrees
        angle = math.degrees(math.atan2(abs(P2[1] - P1[1]), abs(P2[0] - P1[0])))
        if slope > 0:
            cv2.putText(orig, "angle={:.1f}".format(angle), (max(top_p[0]-100, 0), top_p[1] + 15), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 255), 1)
        else:
            cv2.putText(orig, "angle={:.1f}".format(angle), (top_p[0], top_p[1] + 15), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 255), 1)

        # Length along the crack and width across it (the width was the count of the whole map row
        # through the crack's middle: a horizontal crack's length, plus any other crack in that row).
        # The crack is a band: its outline (smoothed, so that the pixel steps of a slanted crack do not
        # count) is twice length plus width, and its map pixels (>= 40, as for its box) cover length
        # times width. Each axis at its own scale.
        inside = np.zeros(gray.shape, np.uint8)
        cv2.drawContours(inside, [c], -1, 1, -1)
        area_px = np.count_nonzero(inside & (cv2.cvtColor(npImage, cv2.COLOR_BGR2GRAY) >= 40))
        outline = cv2.approxPolyDP(c, 1.5, True).reshape(-1, 2).astype(float)
        scale = np.array([pixelsPerMetricWidth, pixelsPerMetricHeight])
        half = np.linalg.norm((np.roll(outline, -1, axis=0) - outline) * scale, axis=1).sum() / 2
        area = area_px * scale[0] * scale[1]
        length = (half + math.sqrt(max(half ** 2 - 4 * area, 0))) / 2
        width = area / max(length, 1e-9)
        width_px = width / math.sqrt(scale[0] * scale[1])

        M = cv2.moments(c)
        # ЗАЩИТА №2: Блокировка деления на ноль, если площадь маски нулевая
        if M["m00"] == 0:
            continue
        cX = int(M["m10"] / M["m00"])
        cY = int(M["m01"] / M["m00"])
        # the width drawn across the crack at its middle
        normal = np.array([P1[1] - P2[1], P2[0] - P1[0]]) / max(dist.euclidean(P1, P2), 1e-9)
        half_across = normal * width_px / 2
        (ax, ay), (bx, by) = np.rint([(cX, cY) - half_across, (cX, cY) + half_across]).astype(int)
        cv2.line(orig, (int(ax), int(ay)), (int(bx), int(by)), (255, 0, 0), 1)
        
        if angle < angle_th:
            cat += 'H'
            cv2.putText(orig, "L={:.1f}".format(length) + unit, (int(tltrX), int(tltrY) + 40), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 255), 1)
            cv2.putText(orig, "W={:.1f}".format(width) + unit, (int(tltrX), int(tltrY) + 55), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 255), 1)
        else:
            cat += 'V'
            cv2.putText(orig, "L={:.1f}".format(length) + unit, (int(tltrX), int(tltrY)), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 255), 1)
            cv2.putText(orig, "W={:.1f}".format(width) + unit, (int(tltrX), int(tltrY) + 15), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 255), 1)
        
        if slope > 0:
            cat += 'L'
        else:
            cat += 'R'
        # the network's highest crack probability p (fused is 2p - 1); it said "Crack percentage", but
        # it is no share of the surface (the artifact's crack_percentage in the database is Gemini's)
        cv2.putText(orig, "cat="+cat + " Crack confidence={:.2f}".format((confidence.item() + 1) / 2), (x1, max(0, y1-5)), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (36,255,12), 1)
        return orig
    return overlay_img

# --- ФУНКЦИИ ИНФЕРЕНСА МОДЕЛИ ---

def tensor2im(input_image, imtype=np.uint8):
    if not isinstance(input_image, np.ndarray):
        if isinstance(input_image, torch.Tensor):
            image_tensor = input_image.data
        else:
            return input_image
        image_numpy = image_tensor[0].cpu().float().numpy()
        if image_numpy.shape[0] == 1:
            image_numpy = np.tile(image_numpy, (3, 1, 1))
        image_numpy = (np.transpose(image_numpy, (1, 2, 0)) + 1) / 2.0 * 255.0
    else:
        image_numpy = input_image
    return image_numpy.astype(imtype)

def bytes_to_array(b: bytes) -> np.ndarray:
    np_bytes = BytesIO(b)
    return np.load(np_bytes, allow_pickle=True)

def read_image(bytesImg, dim=(256, 256)):
    img_transforms = transforms.Compose([transforms.ToTensor(), transforms.Normalize((0.5, 0.5, 0.5), (0.5, 0.5, 0.5))])
    img = np.frombuffer(bytesImg, np.uint8)
    try:
        # imdecode returns None for non-image data and raises cv2.error for an empty buffer
        img = cv2.imdecode(img, cv2.IMREAD_COLOR) if img.size else None
    except cv2.error:
        img = None
    if img is None:
        raise ImageDecodeError("Не удалось декодировать изображение")
    img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    
    w, h = dim
    if w > 0 or h > 0:
        img = cv2.resize(img, (w, h), interpolation=cv2.INTER_CUBIC)
    
    img = img_transforms(Image.fromarray(img.copy()))   
    return img    

def create_model(opt, cp_path='pretrained_net_G.pth'):
    if cp_path == 'pretrained_net_G.pth':
        cp_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'pretrained_net_G.pth')
    model = DeepCrackModel(opt)
    checkpoint = torch.load(cp_path, map_location=torch.device('cpu')) # Принудительно на CPU для ноута
    if hasattr(model.netG, 'module'):
        model.netG.module.load_state_dict(checkpoint, strict=False)
    else:
        model.netG.load_state_dict(checkpoint, strict=False)
    model.eval()
    return model

def overlay(image: np.ndarray, mask: np.ndarray, color = (255, 0, 0), alpha: float = 0.5, resize = (256, 256)) -> np.ndarray:
    color = np.asarray(color).reshape(1, 1, 3)
    colored_mask = np.expand_dims(mask, 0).repeat(3, axis=2)
    masked = np.ma.MaskedArray(image, mask=colored_mask, fill_value=color)
    image_overlay = masked.filled()
    
    if resize is not None:
        image = cv2.resize(image, resize)
        image_overlay = cv2.resize(image_overlay, resize)
    
    image_combined = cv2.addWeighted(image, 1 - alpha, image_overlay, alpha, 0)
    return image_combined

def inference(model, bytesImg, dim, unit, size=(256, 256)):
    # dim: the real width and height of the picture in ``unit`` (for the crack measurements);
    # size: the resolution the network works at (the trained 256, or more for finer cracks)
    image = read_image(bytesImg, size)
    image = image.unsqueeze(0)
    model.set_input({'image': image, 'label': torch.zeros_like(image), 'A_paths':''}) 
    model.test()
    visuals = model.get_current_visuals()
    confidence = visuals['fused'].max()

    for key in visuals.keys():
        visuals[key] = tensor2im(visuals[key])
        
    fused = Image.fromarray(visuals['fused'])
    fused = np.array(fused, dtype='uint8')
    realHeight=dim[1]
    realWidth=dim[0]

    mask = cv2.cvtColor(fused, cv2.COLOR_BGR2GRAY)
    mask[mask < 90] = 0
    mask[mask >= 90] = 255
    cnts = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    
    overlay_img = overlay(tensor2im(image), mask, alpha=0, resize=tuple(size))  # same size as the mask
    cv2.drawContours(image=overlay_img, contours=cnts[0], contourIdx=-1, color=(0, 255, 0), thickness=1, lineType=cv2.LINE_AA)
    
    # Прямой вызов getContours из этого же файла
    contour_img = getContours(fused, overlay_img, realHeight, realWidth, unit, confidence)

    return contour_img if contour_img is not None else overlay_img, visuals
    