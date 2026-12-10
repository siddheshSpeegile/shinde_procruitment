import io
import re
from flask import Blueprint, request, make_response
from PIL import Image, ImageOps
from models import Brand, Product, ProductPhoto, Suggestions, Variant, Size, VariantSize, Vendor, Category, SubCategory, Gender, Pattern, Color, GstMaster
from utils import success_response, error_response, validate_json, TEXT_LIMITS, TEXT_LABELS, _number
from database import db

MAX_PHOTOS = 4
HEX_CODE_RE = re.compile(r'^#[0-9A-Fa-f]{6}$')
MAX_PHOTO_BYTES = 10 * 1024 * 1024  # per photo, as uploaded (before compression)
# Stored photos are resized so their longest side is at most this many px,
# then saved as JPEG at this quality - plenty for a phone screen, a fraction
# of the size of the camera's original.
PHOTO_MAX_SIDE = 1280
PHOTO_JPEG_QUALITY = 80
# Vendor logos only ever show as a small avatar, so they're stored smaller.
VENDOR_LOGO_MAX_SIDE = 512

products_bp = Blueprint('products', __name__, url_prefix='/api')


def _name_taken(table, column, value, id_column=None, exclude_id=None):
    """True when another row already has this name / code (capital letters do not matter)."""
    sql = f"SELECT 1 FROM {table} WHERE LOWER(TRIM({column})) = LOWER(%s)"
    params = [str(value).strip()]
    if exclude_id is not None:
        sql += f" AND {id_column} <> %s"
        params.append(exclude_id)
    return bool(db.execute_query(sql + " LIMIT 1", tuple(params)))


def _check_name_update(data, field, table, id_column, exclude_id):
    """For PUT routes: a name that is sent must not be blank, too long or already used. Returns an error response or None."""
    if field not in data:
        return None
    value = data.get(field)
    label = TEXT_LABELS.get(field, field)
    if not isinstance(value, str) or not value.strip():
        return error_response(f"{label} cannot be empty.", 400)
    data[field] = value.strip()
    if len(data[field]) > TEXT_LIMITS.get(field, 10**6):
        return error_response(f"{label} can have at most {TEXT_LIMITS[field]} characters.", 400)
    if _name_taken(table, field, data[field], id_column, exclude_id):
        return error_response(f'{label} "{data[field]}" already exists.', 409)
    return None


def _price_problem(value):
    """Product cost: a number from 0 up to (not including) 100 crore."""
    n = _number(value)
    if n is None:
        return "Product cost must be a number."
    if n < 0:
        return "Product cost cannot be negative."
    if n >= 1e9:
        return "Product cost is too large."
    return None



# ---------- Color ----------
 
@products_bp.route('/suggestions/<field>', methods=['GET'])
def get_suggestions(field):
    """Autocomplete suggestions for a free-text field that has no
    dedicated lookup table (unlike categories/colors). `field` must be
    one of the whitelisted keys in Suggestions._QUERIES - anything else
    returns a 400, never a dynamically-built query."""
    values = Suggestions.get(field)

    if values is None:
        return error_response(f"Unknown suggestion field: {field}", 400)

    return success_response(values, "Suggestions fetched successfully")


@products_bp.route('/colors', methods=['GET'])
def get_colors():
    colors = Color.get_all()
    if colors is None:
        return error_response("Failed to fetch colors", 500)
    return success_response(colors, "Colors fetched successfully")
 
@products_bp.route('/colors/hex', methods=['GET'])
def get_color_hex():
    """Swatch colour for a colour name, for the Add Variant screen:
    ?name=BLK/GRN -> {hex_code, source}. source is 'saved' (already stored),
    'auto' (guessed from the name) or null - null means the app should ask
    the user to pick the colour."""
    name = (request.args.get('name') or '').strip()
    if not name:
        return error_response("name parameter required", 400)
    hex_code, source = Color.resolve_hex(name)
    return success_response({'name': name, 'hex_code': hex_code, 'source': source}, "Colour resolved")


@products_bp.route('/colors', methods=['POST'])
@validate_json('color_name')
def create_color():
    data = request.get_json()
    if _name_taken('color', 'color_name', data.get('color_name')):
        return error_response(f'Color "{data.get("color_name")}" already exists.', 409)
    color_id = Color.create(data.get('color_name'), hex_code=data.get('hex_code', ''), updated_by=data.get('updated_by'))
    if color_id:
        return success_response({'color_id': color_id}, "Color created successfully", 201)
    return error_response("Failed to create color - name may already exist", 500)
 
@products_bp.route('/colors/<int:color_id>', methods=['PUT'])
def update_color(color_id):
    data = request.get_json()
    problem = _check_name_update(data, 'color_name', 'color', 'color_id', color_id)
    if problem:
        return problem
    allowed = ['color_name', 'hex_code']
    fields = {k: v for k, v in data.items() if k in allowed}
    rows = Color.update(color_id, updated_by=data.get('updated_by'), **fields)
    if rows:
        return success_response({'color_id': color_id}, "Color updated successfully")
    return error_response("Failed to update color - check the color_id exists", 404)
 
@products_bp.route('/colors/<int:color_id>/status', methods=['PATCH'])
@validate_json('status')
def update_color_status(color_id):
    data = request.get_json()
    status = data.get('status')
    if status not in ('active', 'inactive'):
        return error_response("status must be 'active' or 'inactive'", 400)
    rows = Color.update_status(color_id, status, updated_by=data.get('updated_by'))
    if rows:
        return success_response({'color_id': color_id, 'status': status}, "Color status updated")
    return error_response("Failed to update color status - check the color_id exists", 404)



# ---------- Pattern ----------
 
@products_bp.route('/patterns', methods=['GET'])
def get_patterns():
    patterns = Pattern.get_all()
    if patterns is None:
        return error_response("Failed to fetch patterns", 500)
    return success_response(patterns, "Patterns fetched successfully")
 
@products_bp.route('/patterns', methods=['POST'])
@validate_json('pattern_name')
def create_pattern():
    data = request.get_json()
    if _name_taken('pattern', 'pattern_name', data.get('pattern_name')):
        return error_response(f'Pattern "{data.get("pattern_name")}" already exists.', 409)
    pattern_id = Pattern.create(data.get('pattern_name'), updated_by=data.get('updated_by'))
    if pattern_id:
        return success_response({'pattern_id': pattern_id}, "Pattern created successfully", 201)
    return error_response("Failed to create pattern - name may already exist", 500)
 
@products_bp.route('/patterns/<int:pattern_id>', methods=['PUT'])
def update_pattern(pattern_id):
    data = request.get_json()
    problem = _check_name_update(data, 'pattern_name', 'pattern', 'pattern_id', pattern_id)
    if problem:
        return problem
    allowed = ['pattern_name']
    fields = {k: v for k, v in data.items() if k in allowed}
    rows = Pattern.update(pattern_id, updated_by=data.get('updated_by'), **fields)
    if rows:
        return success_response({'pattern_id': pattern_id}, "Pattern updated successfully")
    return error_response("Failed to update pattern - check the pattern_id exists", 404)
 
@products_bp.route('/patterns/<int:pattern_id>/status', methods=['PATCH'])
@validate_json('status')
def update_pattern_status(pattern_id):
    data = request.get_json()
    status = data.get('status')
    if status not in ('active', 'inactive'):
        return error_response("status must be 'active' or 'inactive'", 400)
    rows = Pattern.update_status(pattern_id, status, updated_by=data.get('updated_by'))
    if rows:
        return success_response({'pattern_id': pattern_id, 'status': status}, "Pattern status updated")
    return error_response("Failed to update pattern status - check the pattern_id exists", 404)


# ---------- Gender ----------
 
@products_bp.route('/genders', methods=['GET'])
def get_genders():
    genders = Gender.get_all()
    if genders is None:
        return error_response("Failed to fetch genders", 500)
    return success_response(genders, "Genders fetched successfully")
 
@products_bp.route('/genders', methods=['POST'])
@validate_json('gender_name')
def create_gender():
    data = request.get_json()
    if _name_taken('gender', 'gender_name', data.get('gender_name')):
        return error_response(f'Gender "{data.get("gender_name")}" already exists.', 409)
    gender_id = Gender.create(data.get('gender_name'), updated_by=data.get('updated_by'))
    if gender_id:
        return success_response({'gender_id': gender_id}, "Gender created successfully", 201)
    return error_response("Failed to create gender - name may already exist", 500)
 
@products_bp.route('/genders/<int:gender_id>', methods=['PUT'])
def update_gender(gender_id):
    data = request.get_json()
    problem = _check_name_update(data, 'gender_name', 'gender', 'gender_id', gender_id)
    if problem:
        return problem
    allowed = ['gender_name']
    fields = {k: v for k, v in data.items() if k in allowed}
    rows = Gender.update(gender_id, updated_by=data.get('updated_by'), **fields)
    if rows:
        return success_response({'gender_id': gender_id}, "Gender updated successfully")
    return error_response("Failed to update gender - check the gender_id exists", 404)
 
@products_bp.route('/genders/<int:gender_id>/status', methods=['PATCH'])
@validate_json('status')
def update_gender_status(gender_id):
    data = request.get_json()
    status = data.get('status')
    if status not in ('active', 'inactive'):
        return error_response("status must be 'active' or 'inactive'", 400)
    rows = Gender.update_status(gender_id, status, updated_by=data.get('updated_by'))
    if rows:
        return success_response({'gender_id': gender_id, 'status': status}, "Gender status updated")
    return error_response("Failed to update gender status - check the gender_id exists", 404)


# ---------- Category ----------
 
@products_bp.route('/categories', methods=['GET'])
def get_categories():
    categories = Category.get_all()
    if categories is None:
        return error_response("Failed to fetch categories", 500)
    return success_response(categories, "Categories fetched successfully")
 
def _sub_category_names(data):
    """The sub-category list sent with a category: (names, None), or (None, error_response). None names = not sent."""
    if 'sub_categories' not in data:
        return None, None
    raw = data.get('sub_categories')
    if not isinstance(raw, list) or len(raw) > 200:
        return None, error_response("sub_categories must be a list of names.", 400)
    names, seen = [], set()
    for item in raw:
        name = re.sub(r'\s+', ' ', str(item or '')).strip()
        if not name:
            continue
        if len(name) > 150:
            return None, error_response("A sub-category name can have at most 150 characters.", 400)
        if name.lower() not in seen:
            seen.add(name.lower())
            names.append(name)
    return names, None

@products_bp.route('/categories', methods=['POST'])
@validate_json('category_name')
def create_category():
    data = request.get_json()
    names, problem = _sub_category_names(data)
    if problem:
        return problem
    if _name_taken('category', 'category_name', data.get('category_name')):
        return error_response(f'Category "{data.get("category_name")}" already exists.', 409)
    category_id = Category.create(data.get('category_name'), updated_by=data.get('updated_by'))
    if not category_id:
        return error_response("Failed to create category - name may already exist", 500)
    if names and not SubCategory.sync(category_id, names, data.get('updated_by')):
        return error_response("The category was created but its sub-categories could not be saved.", 500)
    return success_response({'category_id': category_id}, "Category created successfully", 201)

@products_bp.route('/categories/<int:category_id>', methods=['PUT'])
def update_category(category_id):
    data = request.get_json() or {}
    if not Category.get_by_id(category_id):
        return error_response("Failed to update category - check the category_id exists", 404)
    problem = _check_name_update(data, 'category_name', 'category', 'category_id', category_id)
    if problem:
        return problem
    names, problem = _sub_category_names(data)
    if problem:
        return problem
    if 'category_name' in data and not Category.update(category_id, updated_by=data.get('updated_by'), category_name=data.get('category_name')):
        return error_response("Failed to update category - the name may already exist", 409)
    if names is not None and not SubCategory.sync(category_id, names, data.get('updated_by')):
        return error_response("The sub-categories could not be saved.", 500)
    return success_response({'category_id': category_id}, "Category updated successfully")

@products_bp.route('/categories/<int:category_id>/status', methods=['PATCH'])
@validate_json('status')
def update_category_status(category_id):
    data = request.get_json()
    status = data.get('status')
    if status not in ('active', 'inactive'):
        return error_response("status must be 'active' or 'inactive'", 400)
    rows = Category.update_status(category_id, status, updated_by=data.get('updated_by'))
    if rows:
        return success_response({'category_id': category_id, 'status': status}, "Category status updated")
    return error_response("Failed to update category status - check the category_id exists", 404)


# ---------- Sub-category (stored in the database; added and changed from the Categories screen) ----------

@products_bp.route('/brands', methods=['GET'])
def get_brands():
    """Every brand for the Add Product dropdown: [{brand_key, brand_name}], from shinde_shoes."DimBrand"."""
    rows = Brand.get_all()
    if rows is None:
        return error_response("Failed to fetch brands", 500)
    return success_response(rows, "Brands fetched successfully")


@products_bp.route('/sub-categories', methods=['GET'])
def get_sub_categories():
    """All sub-categories with their category's name; ?categoryId= limits it to one category."""
    category_id = request.args.get('categoryId')
    if category_id and not category_id.isdigit():
        return error_response("categoryId must be a number", 400)
    rows = SubCategory.get_all(category_id)
    if rows is None:
        return error_response("Failed to fetch sub-categories", 500)
    return success_response(rows, "Sub-categories fetched successfully")


def _category_pair(category_id, sub_category_id):
    """Checks a product's category / sub-category. Returns (category_id, sub_category_id, None) with the
    category filled in from the sub-category when only that was sent, or (None, None, error_response)."""
    def number(v):
        return int(v) if str(v or '').strip().isdigit() else None
    cat, sub_id = number(category_id), number(sub_category_id)
    if category_id not in (None, '') and cat is None or sub_category_id not in (None, '') and sub_id is None:
        return None, None, error_response("Choose a category and sub-category from the lists.", 400)
    if sub_id:
        sub_row = SubCategory.get_by_id(sub_id)
        if not sub_row or sub_row['status'] != 'active':
            return None, None, error_response("Choose an active sub-category.", 400)
        if cat and cat != sub_row['category_id']:
            return None, None, error_response("This sub-category does not belong to the chosen category.", 400)
        cat = sub_row['category_id']
    if cat:
        cat_row = Category.get_by_id(cat)
        if not cat_row or cat_row['status'] != 'active':
            return None, None, error_response("Choose an active category.", 400)
    return cat, sub_id, None




# VENDORS

@products_bp.route('/vendors', methods=['GET'])
def get_vendors():
    """Get all vendors"""
    vendors = Vendor.get_all()

    if vendors is None:
        return error_response("Failed to fetch vendors", 500)

    return success_response(vendors, "Vendors fetched successfully")

@products_bp.route('/vendors', methods=['POST'])
@validate_json('vendor_name')
def create_vendor():
    """Add a new vendor"""
    data = request.get_json()
    code = data.get('vendor_code').strip() if isinstance(data.get('vendor_code'), str) else ''
    if _name_taken('vendor', 'vendor_name', data.get('vendor_name')):
        return error_response("A supplier with this name already exists.", 409)
    if code and _name_taken('vendor', 'vendor_code', code):
        return error_response("That supplier code is already used by another supplier.", 409)
 
    vendor_id = Vendor.create(
        vendor_name=data.get('vendor_name'),
        vendor_short_name=data.get('vendor_short_name', ''),
        # Blank -> NULL, not '': vendor_code has a unique index that skips
        # only NULLs, so saving '' let just ONE vendor ever have no code.
        vendor_code=(data.get('vendor_code') or '').strip() or None,
        address=data.get('address', ''),
        contact_person=data.get('contact_person', ''),
        mobile_number=data.get('mobile_number', ''),
        email=data.get('email', ''),
        gst_number=data.get('gst_number', ''),
        pan_number=data.get('pan_number', ''),
        remarks=data.get('remarks', ''),
        logo_url=data.get('logo_url', ''),
        updated_by=data.get('updated_by')
    )
 
    if vendor_id:
        return success_response({'vendor_id': vendor_id}, "Vendor created successfully", 201)
    else:
        return error_response("Failed to create vendor - check vendor_code isn't already in use", 500)
 
 
@products_bp.route('/vendors/<int:vendor_id>', methods=['PUT'])
@validate_json('vendor_name')
def update_vendor(vendor_id):
    """Edit an existing vendor - partial update, only sent fields change"""
    data = request.get_json()
    problem = _check_name_update(data, 'vendor_name', 'vendor', 'vendor_id', vendor_id)
    if problem:
        return problem
    if isinstance(data.get('vendor_code'), str) and data['vendor_code'].strip():
        if len(data['vendor_code'].strip()) > TEXT_LIMITS['vendor_code']:
            return error_response(f"Supplier code can have at most {TEXT_LIMITS['vendor_code']} characters.", 400)
        if _name_taken('vendor', 'vendor_code', data['vendor_code'], 'vendor_id', vendor_id):
            return error_response("That supplier code is already used by another supplier.", 409)

    # Only pass through fields that were actually included in the request -
    # do NOT default missing ones to '', or they'll silently overwrite
    # existing data (this was the bug).
    allowed_fields = ['vendor_name', 'vendor_short_name', 'vendor_code', 'address',
                       'contact_person', 'mobile_number', 'email', 'gst_number',
                       'pan_number', 'remarks', 'logo_url']
    fields_to_update = {k: v for k, v in data.items() if k in allowed_fields}
    if 'vendor_code' in fields_to_update:
        # Same as create: a blank code is stored as NULL (see create_vendor)
        fields_to_update['vendor_code'] = (fields_to_update['vendor_code'] or '').strip() or None

    rows = Vendor.update(vendor_id, updated_by=data.get('updated_by'), **fields_to_update)

    if rows:
        return success_response({'vendor_id': vendor_id}, "Vendor updated successfully")
    else:
        return error_response("Failed to update vendor - check the vendor_id exists", 404) 
 
@products_bp.route('/vendors/<int:vendor_id>/status', methods=['PATCH'])
@validate_json('status')
def update_vendor_status(vendor_id):
    """Activate/deactivate a vendor"""
    data = request.get_json()
    status = data.get('status')
 
    if status not in ('active', 'inactive'):
        return error_response("status must be 'active' or 'inactive'", 400)
 
    rows = Vendor.update_status(vendor_id, status, updated_by=data.get('updated_by'))
 
    if rows:
        return success_response({'vendor_id': vendor_id, 'status': status}, "Vendor status updated")
    else:
        return error_response("Failed to update vendor status - check the vendor_id exists", 404)


@products_bp.route('/vendors/<int:vendor_id>/logo', methods=['PUT'])
def upload_vendor_logo(vendor_id):
    """Set or replace a vendor's logo. Body is multipart/form-data with the
    image under 'logo' (JPG/PNG). The image is resized and stored in the DB
    (vendor.logo_data column), and vendor.logo_url is pointed at
    GET /api/vendors/<id>/logo. Returns the new logo_url."""
    file = request.files.get('logo')
    if not file:
        return error_response("No logo image provided", 400)

    data = file.read()
    if len(data) > MAX_PHOTO_BYTES:
        return error_response("Logo must be 10MB or smaller", 400)
    if not _detect_image_mime(data):
        return error_response("Only JPG and PNG files are allowed", 400)
    try:
        compressed, mime_type = _compress_photo(data, max_side=VENDOR_LOGO_MAX_SIDE)
    except ValueError:
        return error_response("The image is damaged or can't be read", 400)

    logo_url = Vendor.update_logo(vendor_id, compressed, mime_type)
    if not logo_url:
        return error_response("Vendor not found", 404)

    return success_response({'vendor_id': vendor_id, 'logo_url': logo_url}, "Vendor logo updated")


@products_bp.route('/vendors/<int:vendor_id>/logo', methods=['GET'])
def get_vendor_logo(vendor_id):
    """Serves a vendor's logo bytes straight from the DB. The stored
    logo_url carries a ?v=<timestamp> that changes on every upload, so
    each version has its own URL and can be cached indefinitely - a new
    logo is a new URL, never a stale cached image."""
    logo = Vendor.get_logo(vendor_id)
    if not logo:
        return error_response("Logo not found", 404)

    response = make_response(logo['data'])
    response.headers['Content-Type'] = logo['mime_type'] or 'image/jpeg'
    response.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
    return response
 

# PRODUCTS

@products_bp.route('/products', methods=['GET'])
def get_products():
    """Get all products for a vendor"""
    vendor_id = request.args.get('vendorId')
    
    if not vendor_id:
        return error_response("vendorId parameter required", 400)
    
    products = Product.get_all_by_vendor(vendor_id)
    
    if products is None:
        return error_response("Failed to fetch products", 500)
    
    return success_response(products, "Products fetched successfully")

@products_bp.route('/products/<int:product_id>', methods=['GET'])
def get_product(product_id):
    """Get a specific product"""
    product = Product.get_by_id(product_id)
    
    if not product:
        return error_response("Product not found", 404)
    
    return success_response(product, "Product fetched successfully")

def _detect_image_mime(data):
    """Identify JPEG/PNG from the file's own leading bytes rather than
    trusting the filename or the client-sent Content-Type."""
    if data.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    return None


def _compress_photo(data, max_side=PHOTO_MAX_SIDE):
    """Shrink an uploaded photo before it's stored in the DB: fix phone
    rotation (EXIF orientation), scale the longest side down to
    max_side px, and re-encode as JPEG. Re-encoding also drops all
    EXIF metadata, including the GPS location phones embed. PNGs become
    JPEGs too, with any transparency flattened onto white.

    Returns (jpeg_bytes, 'image/jpeg'). Raises ValueError if the bytes
    can't be decoded as an image."""
    try:
        img = Image.open(io.BytesIO(data))
        # For JPEGs, lets the decoder downscale while decoding - much less
        # memory/CPU than decoding a full 12MP photo and resizing after.
        img.draft('RGB', (max_side, max_side))
        img = ImageOps.exif_transpose(img)

        if img.mode in ('RGBA', 'LA') or (img.mode == 'P' and 'transparency' in img.info):
            img = img.convert('RGBA')
            background = Image.new('RGB', img.size, (255, 255, 255))
            background.paste(img, mask=img.getchannel('A'))
            img = background
        elif img.mode != 'RGB':
            img = img.convert('RGB')

        img.thumbnail((max_side, max_side), Image.LANCZOS)

        out = io.BytesIO()
        img.save(out, format='JPEG', quality=PHOTO_JPEG_QUALITY, optimize=True, progressive=True)
        return out.getvalue(), 'image/jpeg'
    except (OSError, Image.DecompressionBombError) as e:
        raise ValueError(f"Could not read image: {e}")


@products_bp.route('/products', methods=['POST'])
def create_product():
    """Create a new product together with its photos. status defaults to
    'active'.

    Body is multipart/form-data (not JSON):
      fields: vendor_id, v_prod_id, product_name, price,
              customer_product_id?, remarks?, status?
      files:  photos - 1 to MAX_PHOTOS image files (JPG/PNG), repeated
              under the same 'photos' key, in display order

    Photo bytes are stored in product_photo.image_data (BYTEA) in the same
    transaction as the product. The first photo becomes the cover
    (product.photo_url), which - like each photo's photo_url - points at
    GET /api/product-photos/<id>."""
    form = request.form
    for field in ('vendor_id', 'v_prod_id', 'product_name', 'price'):
        if not form.get(field, '').strip():
            return error_response(f"Missing required field: {field}", 400)

    try:
        price = float(form['price'])
    except ValueError:
        return error_response("price must be a number", 400)
    problem = _price_problem(price)
    if problem:
        return error_response(problem, 400)

    try:
        vendor_id = int(form['vendor_id'])
    except ValueError:
        return error_response("vendor_id must be a number", 400)
    if not Vendor.get_by_id(vendor_id):
        return error_response("Vendor not found", 404)

    # Checked before any photo is processed - no point compressing photos
    # for a product that's going to be rejected anyway.
    v_prod_id = form['v_prod_id'].strip()
    if Product.exists_for_vendor(vendor_id, v_prod_id):
        return error_response("Product is already available", 409)

    category_id, sub_category_id, problem = _category_pair(form.get('category_id'), form.get('sub_category_id'))
    if problem:
        return problem

    # Optional brand (older app versions don't send one). The name is taken
    # from the master table, not from the app, so it's always the official one.
    brand_key, brand_name = None, None
    raw_brand = (form.get('brand_key') or '').strip()
    if raw_brand:
        if not raw_brand.isdigit():
            return error_response("Choose a brand from the list.", 400)
        brand = Brand.get_by_key(int(raw_brand))
        if not brand:
            return error_response("Choose a brand from the list.", 400)
        brand_key, brand_name = brand['brand_key'], brand['brand_name']

    files = request.files.getlist('photos')
    if not files:
        return error_response("At least 1 product photo is required", 400)
    if len(files) > MAX_PHOTOS:
        return error_response(f"A product can have at most {MAX_PHOTOS} photos", 400)

    photos = []
    for file in files:
        data = file.read()
        if len(data) > MAX_PHOTO_BYTES:
            return error_response("Each photo must be 10MB or smaller", 400)
        if not _detect_image_mime(data):
            return error_response("Only JPG and PNG files are allowed", 400)
        try:
            compressed, mime_type = _compress_photo(data)
        except ValueError:
            return error_response("One of the photos is damaged or can't be read", 400)
        photos.append({'data': compressed, 'mime_type': mime_type})

    result = Product.create_with_photos(
        vendor_id,
        v_prod_id,
        form['product_name'].strip(),
        photos,
        form.get('customer_product_id', '').strip(),
        form.get('remarks', '').strip(),
        price,
        form.get('status', 'active'),
        category_id,
        sub_category_id,
        brand_key,
        brand_name,
    )

    if result:
        return success_response(
            {
                'product_id': result['product_id'],
                'photo_url': result['photo_urls'][0],
                'photo_urls': result['photo_urls'],
            },
            "Product created successfully",
            201,
        )
    else:
        return error_response("Failed to create product", 500)


@products_bp.route('/product-photos/<int:photo_id>', methods=['GET'])
def get_product_photo_image(photo_id):
    """Serves one photo's bytes straight from the DB - this is the URL
    stored in photo_url, so <Image source={{ uri }}> loads it directly.
    A photo's bytes never change (editing photos inserts new rows with new
    ids), so clients may cache it indefinitely."""
    image = ProductPhoto.get_image(photo_id)
    if not image:
        return error_response("Photo not found", 404)

    response = make_response(image['data'])
    response.headers['Content-Type'] = image['mime_type'] or 'image/jpeg'
    response.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
    return response


@products_bp.route('/products/<int:product_id>/photos', methods=['GET'])
def get_product_photos(product_id):
    """The full ordered set of a product's photos (1-4), for anywhere
    that wants to show more than just the cover photo."""
    photos = ProductPhoto.get_for_product(product_id)

    if photos is None:
        return error_response("Failed to fetch product photos", 500)

    return success_response(photos, "Product photos fetched successfully")


@products_bp.route('/products/<int:product_id>', methods=['PUT'])
@validate_json('v_prod_id', 'product_name', 'photo_url', 'price')
def update_product(product_id):
    """Update an existing product's fields."""
    data = request.get_json()
    v_prod_id = data.get('v_prod_id')
    product_name = data.get('product_name')
    photo_url = data.get('photo_url')
    customer_product_id = data.get('customer_product_id', '')
    remarks = data.get('remarks', '')
    price = data.get('price', 0)
    status = data.get('status', 'active')
    problem = _price_problem(price)
    if problem:
        return error_response(problem, 400)

    # Category / sub-category are only touched when the caller sends them (the mobile app does not).
    pair = None
    if 'category_id' in data or 'sub_category_id' in data:
        category_id, sub_category_id, problem = _category_pair(data.get('category_id'), data.get('sub_category_id'))
        if problem:
            return problem
        pair = (category_id, sub_category_id)

    rows = Product.update(product_id, v_prod_id, product_name, photo_url, customer_product_id, remarks, price, status)
    if pair is not None:
        Product.set_categories(product_id, *pair)
        rows = rows or 1

    if rows:
        return success_response({'product_id': product_id}, "Product updated successfully")
    else:
        return error_response("Failed to update product", 500)

# VARIANTS

@products_bp.route('/variants', methods=['GET'])
def get_variants():
    """Get all variants for a product"""
    product_id = request.args.get('productId')
    
    if not product_id:
        return error_response("productId parameter required", 400)
    
    variants = Variant.get_all_by_product(product_id)
    
    if variants is None:
        return error_response("Failed to fetch variants", 500)
    
    return success_response(variants, "Variants fetched successfully")

@products_bp.route('/variants/<int:variant_id>', methods=['GET'])
def get_variant(variant_id):
    """Get a specific variant"""
    variant = Variant.get_by_id(variant_id)
    
    if not variant:
        return error_response("Variant not found", 404)
    
    return success_response(variant, "Variant fetched successfully")

@products_bp.route('/variants', methods=['POST'])
@validate_json('product_id', 'category_id', 'gender_id', 'pattern_id', 'color_id')
def create_variant():
    """Create a new variant"""
    data = request.get_json()
    product_id = data.get('product_id')
    category_id = data.get('category_id')
    gender_id = data.get('gender_id')
    pattern_id = data.get('pattern_id')
    color_id = data.get('color_id')
    
    if Variant.exists(product_id, category_id, color_id):
        return error_response("This product already has a variant with this category and colour.", 409)

    variant_id = Variant.create(product_id, category_id, gender_id, pattern_id, color_id)
    
    if variant_id:
        return success_response({'variant_id': variant_id}, "Variant created successfully", 201)
    else:
        return error_response("Failed to create variant", 500)

@products_bp.route('/variants/quick', methods=['POST'])
@validate_json('product_id', 'category', 'color')
def create_variant_quick():
    """Create a variant from free-text field names (Add Variant screen).
    Category/Color/Pattern are looked up by name, created if new. Gender
    is no longer collected on this screen - variants are created with
    gender_id = NULL."""
    data = request.get_json()
    product_id = data.get('product_id')
    category = data.get('category')
    color = data.get('color')
    pattern = data.get('pattern') or 'Standard'
    remarks = data.get('remarks') or ''
    # Optional: the swatch colour the user picked on Add Variant, sent only
    # when the colour name couldn't be matched to one automatically.
    color_hex = data.get('hex_code') or None
    if color_hex and not HEX_CODE_RE.match(color_hex):
        return error_response("hex_code must look like #RRGGBB", 400)

    # strict=true (the admin panel): only existing, active category / colour / pattern are accepted.
    # Without it (the mobile app) unknown names are created on the fly, as before.
    if data.get('strict'):
        if not Category.find_id(category, active_only=True):
            return error_response("Choose a category from the list.", 400)
        if not Color.find_id(color, active_only=True):
            return error_response("Choose a colour from the list.", 400)
        if data.get('pattern') and not Pattern.find_id(pattern, active_only=True):
            return error_response("Choose a pattern from the list.", 400)

    # master=dim (the mobile app): the category / colour were picked from the master lists
    # (shinde_shoes."DimCategory" / "DimColour"), so anything not on those lists is refused.
    if data.get('master') == 'dim':
        if not Suggestions.contains('category', category):
            return error_response("Choose a category from the list.", 400)
        if not Suggestions.contains('colour', color):
            return error_response("Choose a colour from the list.", 400)

    # The same product cannot have two variants with the same category and colour.
    existing_cat, existing_col = Category.find_id(category), Color.find_id(color)
    if existing_cat and existing_col and Variant.exists(product_id, existing_cat, existing_col):
        return error_response(f"This product already has a {str(color).strip()} variant in {str(category).strip()}.", 409)

    variant_id = Variant.create_from_names(product_id, category, color, pattern, remarks, color_hex=color_hex)

    if variant_id:
        hex_code, _ = Color.resolve_hex(color)
        return success_response({'variant_id': variant_id, 'hex_code': hex_code}, "Variant created successfully", 201)
    else:
        return error_response("Failed to create variant", 500)

# SIZES

@products_bp.route('/sizes', methods=['GET'])
def get_all_sizes():
    """Get all available sizes"""
    sizes = Size.get_all()
    
    if sizes is None:
        return error_response("Failed to fetch sizes", 500)
    
    return success_response(sizes, "Sizes fetched successfully")

@products_bp.route('/available-sizes', methods=['GET'])
def get_available_sizes():
    """Get sizes not yet assigned to a variant"""
    variant_id = request.args.get('variantId')
    
    if not variant_id:
        return error_response("variantId parameter required", 400)
    
    sizes = Size.get_available_for_variant(variant_id)
    
    if sizes is None:
        return error_response("Failed to fetch available sizes", 500)
    
    return success_response(sizes, "Available sizes fetched successfully")

@products_bp.route('/variant-sizes', methods=['GET'])
def get_variant_sizes():
    """Get all sizes with assigned/unassigned flag for a variant (Size Catalog screen)"""
    variant_id = request.args.get('variantId')

    if not variant_id:
        return error_response("variantId parameter required", 400)

    # New clients ask for template=2 and get every UK/EUR size; old app versions get UK Adult 1-12 only.
    sizes = Size.get_all_with_assignment(variant_id, full_template=request.args.get('template') == '2')

    if sizes is None:
        return error_response("Failed to fetch variant sizes", 500)

    return success_response(sizes, "Variant sizes fetched successfully")

@products_bp.route('/assign-sizes', methods=['POST'])
@validate_json('variant_id', 'size_ids')
def assign_sizes():
    """Assign multiple sizes to a variant"""
    data = request.get_json()
    variant_id = data.get('variant_id')
    size_ids = data.get('size_ids')  # Should be a list
    
    if not isinstance(size_ids, list) or len(size_ids) == 0:
        return error_response("size_ids must be a non-empty list", 400)
    
    success = VariantSize.assign_sizes(variant_id, size_ids)
    
    if success:
        return success_response(None, "Sizes assigned successfully", 201)
    else:
        return error_response("Failed to assign sizes", 500)


@products_bp.route('/sizes', methods=['POST'])
@validate_json('size_value')
def create_size():
    data = request.get_json()
    # Older clients send only size_value: that is a UK Adult size.
    system = data.get('size_system') or 'UK'
    group = data.get('size_group') or 'Adult'
    problem = Size.check(system, group, data.get('size_value'))
    if problem:
        return error_response(problem, 400)
    size_id = Size.create(data.get('size_value'), system, group, updated_by=data.get('updated_by'))
    if size_id:
        return success_response({'size_id': size_id}, "Size created successfully", 201)
    return error_response("Failed to create size - this size already exists in that list", 409)

@products_bp.route('/sizes/<int:size_id>', methods=['PUT'])
def update_size(size_id):
    data = request.get_json()
    current = Size.get_by_id(size_id)
    if not current:
        return error_response("Failed to update size - check the size_id exists", 404)
    allowed = ['size_value']
    fields = {k: v for k, v in data.items() if k in allowed}
    if 'size_value' in fields:
        problem = Size.check(current['size_system'], current['size_group'], fields['size_value'])
        if problem:
            return error_response(problem, 400)
        fields['size_value'] = str(fields['size_value']).strip().upper()
    rows = Size.update(size_id, updated_by=data.get('updated_by'), **fields)
    if rows:
        return success_response({'size_id': size_id}, "Size updated successfully")
    return error_response("Failed to update size - it may already exist in that list", 409)
 
@products_bp.route('/sizes/<int:size_id>/status', methods=['PATCH'])
@validate_json('status')
def update_size_status(size_id):
    data = request.get_json()
    status = data.get('status')
    if status not in ('active', 'inactive'):
        return error_response("status must be 'active' or 'inactive'", 400)
    rows = Size.update_status(size_id, status, updated_by=data.get('updated_by'))
    if rows:
        return success_response({'size_id': size_id, 'status': status}, "Size status updated")
    return error_response("Failed to update size status - check the size_id exists", 404)


# Add these to routes/products.py.
# Make sure GstMaster is imported: from models import ..., GstMaster

@products_bp.route('/gst-rates', methods=['GET'])
def get_gst_rates():
    rates = GstMaster.get_all()
    if rates is None:
        return error_response("Failed to fetch GST rates", 500)
    return success_response(rates, "GST rates fetched successfully")

@products_bp.route('/gst-rates', methods=['POST'])
@validate_json('gst_rate')
def create_gst_rate():
    data = request.get_json()
    rate = _number(data.get('gst_rate'))
    if rate is None or not 0 <= rate <= 100:
        return error_response("GST rate must be a number between 0 and 100.", 400)
    gst_id = GstMaster.create(data.get('gst_rate'), description=data.get('description', ''), updated_by=data.get('updated_by'))
    if gst_id:
        return success_response({'gst_id': gst_id}, "GST rate created successfully", 201)
    return error_response("Failed to create GST rate - it may already exist", 500)

@products_bp.route('/gst-rates/<int:gst_id>', methods=['PUT'])
def update_gst_rate(gst_id):
    data = request.get_json()
    allowed = ['gst_rate', 'description']
    fields = {k: v for k, v in data.items() if k in allowed}
    rows = GstMaster.update(gst_id, updated_by=data.get('updated_by'), **fields)
    if rows:
        return success_response({'gst_id': gst_id}, "GST rate updated successfully")
    return error_response("Failed to update GST rate - check the gst_id exists", 404)

@products_bp.route('/gst-rates/<int:gst_id>/status', methods=['PATCH'])
@validate_json('status')
def update_gst_rate_status(gst_id):
    data = request.get_json()
    status = data.get('status')
    if status not in ('active', 'inactive'):
        return error_response("status must be 'active' or 'inactive'", 400)
    rows = GstMaster.update_status(gst_id, status, updated_by=data.get('updated_by'))
    if rows:
        return success_response({'gst_id': gst_id, 'status': status}, "GST rate status updated")
    return error_response("Failed to update GST rate status - check the gst_id exists", 404)

@products_bp.route('/gst-rates/<int:gst_id>/usage', methods=['GET'])
def get_gst_rate_usage(gst_id):
    usage_count = GstMaster.get_usage(gst_id)
    if usage_count is None:
        return error_response("GST rate not found", 404)
    return success_response({'gst_id': gst_id, 'usage_count': usage_count}, "Usage fetched successfully")