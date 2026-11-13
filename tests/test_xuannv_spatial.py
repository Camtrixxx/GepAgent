"""Run in the optional inference environment; synthetic data has known geometry."""
import io
import pickle

import pytest
np = pytest.importorskip("numpy")
pytest.importorskip("scipy")
pytest.importorskip("rasterio")
pytest.importorskip("pyproj")
pytest.importorskip("shapely")
from affine import Affine
from pyproj import Transformer
from scipy.ndimage import uniform_filter
from shapely.geometry import box, mapping
from shapely.ops import transform

from gep_core import xuannv
from gep_core.xuannv import DatasetError
from gep_core.xuannv_spatial import selection, describe, soil_retention, similar_places
from gep_core.xuannv_inference import features, postprocess, ModelUnpickler
from gep_core.xuannv_inference import predict


class FakeAssets:
    shape = (64, 64)
    transform = Affine(10, 0, 418374.2363, 0, -10, 4446003.0214)
    grid = {"crs": "EPSG:32650"}

    def __init__(self):
        rng = np.random.default_rng(7)
        self.arrays = {f"embedding/emb_f16_{m}.npy": rng.normal(0, .1, (64, *self.shape)).astype(np.float16)
                       for m in xuannv.MONTHS}
        self.arrays.update({f"aux/ndvi_2025{m:02d}.npy": np.full(self.shape, m/20, np.float32) for m in range(1, 13)})
        self.arrays["embedding/valid.npy"] = np.ones((6, *self.shape), np.uint8)
        self.arrays["aux/aoi.npy"] = np.ones(self.shape, np.uint8)
        self.arrays["products/final_class.npy"] = np.full(self.shape, 2, np.uint8)
        self.rasters = {"products/C_log_annual_10m.tif": np.zeros(self.shape),
                        "products/LS_cop30_10m.tif": np.ones(self.shape)}

    def array(self, name, window=None):
        a = self.arrays[name]
        if window is None:
            return a
        r0, r1, c0, c1 = window
        return a[..., r0:r1, c0:c1]

    def raster(self, name, window):
        r0, r1, c0, c1 = window
        return self.rasters[name][None, r0:r1, c0:c1]

    def provenance(self):
        return {"fixture": True}


def polygon_for(assets, r0, r1, c0, c1):
    west, north = assets.transform*(c0, r0)
    east, south = assets.transform*(c1, r1)
    return mapping(transform(Transformer.from_crs("EPSG:32650", "EPSG:4326", always_xy=True).transform,
                             box(west, south, east, north)))


def test_polygon_pixel_centres_and_uint8_mask_have_exact_area():
    a = FakeAssets()
    win, mask, info = selection(a, polygon_for(a, 8, 24, 10, 30))
    assert mask.sum() == 16*20
    assert info["covered_horizontal_area_hm2"] == 3.2
    assert info["outside_aoi_pixels"] == 0
    assert info["scope"] != "海淀全区"


def test_partial_aoi_coverage_is_reported_without_inventing_data():
    a = FakeAssets()
    a.arrays["aux/aoi.npy"][:, :16] = 0
    _, mask, info = selection(a, polygon_for(a, 0, 32, 0, 32))
    assert mask.sum() == 512 and info["outside_aoi_pixels"] == 512
    assert info["requested_geometry_area_m2"] == pytest.approx(102400, rel=1e-7)


@pytest.mark.parametrize("geometry", [[116.3, 40, 116.2, 40.1], [116.3, 40, float('nan'), 40.1],
                                    [116.3, 40], {"type":"Point", "coordinates":[116.3,40]},
                                    {"type":"Polygon", "coordinates":[[[116.2,40],[116.3,40.1],[116.2,40.1],[116.3,40],[116.2,40]]]}])
def test_bad_geometry_cannot_turn_into_whole_region(geometry):
    with pytest.raises(DatasetError, match="WGS84"):
        selection(FakeAssets(), geometry)


def test_empty_and_distant_geometries_are_explicit_errors():
    a = FakeAssets()
    a.arrays["aux/aoi.npy"][:] = 0
    with pytest.raises(DatasetError) as e:
        selection(a, None)
    assert e.value.code == "E_XUANNV_EMPTY"
    with pytest.raises(DatasetError) as e:
        selection(a, [120, 40, 120.1, 40.1])
    assert e.value.code == "E_XUANNV_EXTENT"


def test_no_data_statistics_have_null_mean_and_explicit_coverage():
    result = describe(np.array([np.nan, 2., 4.]), np.array([True, True, True]))
    assert result == {"valid_pixels": 2, "missing_pixels": 1, "mean": 3., "min": 2., "max": 4.}
    assert describe(np.array([np.nan]), np.array([True]))["mean"] is None


@pytest.mark.parametrize("window", [(0, 11, 0, 12), (12, 24, 15, 28), (55, 64, 51, 64)])
def test_588_features_and_window_halo_agree_with_full_grid_recipe(window):
    a = FakeAssets()
    a.arrays["embedding/valid.npy"][:, 20:24, 20:24] = 0
    x, v = features(a, window)
    full, _ = features(a, (0, 64, 0, 64))
    r0, r1, c0, c1 = window
    expected = full.reshape(64, 64, 588)[r0:r1, c0:c1].reshape(-1, 588)
    assert x.shape == ((r1-r0)*(c1-c0), 588)
    np.testing.assert_array_equal(x[:, :384], expected[:, :384])
    np.testing.assert_allclose(x[:, 384:576], expected[:, 384:576], atol=2e-6, rtol=1e-3)
    np.testing.assert_array_equal(x[:, 576:], expected[:, 576:])
    assert v.dtype == bool


def test_postprocessing_fills_known_reference_and_merges_tiny_patch():
    aoi = np.zeros((30, 30), bool); aoi[3:27, 3:27] = True
    raw = np.where(aoi, 2, 0).astype(np.uint8)
    raw[12, 12] = 1
    raw[15, 15] = 0
    valid = aoi.copy(); valid[15, 15] = False
    final, low = postprocess(raw, np.full_like(raw, 2), np.full(raw.shape, .9, np.float32), valid, aoi, np.full_like(raw, 2))
    assert np.all(final[aoi] == 2) and not final[~aoi].any() and not low.any()


def test_only_audited_pickle_types_can_be_loaded():
    class Unexpected:
        def __reduce__(self):
            return eval, ("1+1",)
    with pytest.raises(DatasetError) as e:
        ModelUnpickler(io.BytesIO(pickle.dumps(Unexpected()))).load()
    assert e.value.code == "E_XUANNV_MODEL"


def test_large_live_prediction_fails_before_loading_any_model_or_features():
    with pytest.raises(DatasetError) as exc:
        predict(None, (0, 1024, 0, 1024))
    assert exc.value.code == "E_XUANNV_LIMIT"


def lonlat(a, r, c):
    return list(Transformer.from_crs(a.grid["crs"], "EPSG:4326", always_xy=True).transform(*(a.transform*(c+.5, r+.5))))


def test_similarity_finds_known_duplicate_vector_excludes_self_and_missing_pixels():
    a = FakeAssets()
    for month in xuannv.MONTHS:
        grid = a.arrays[f"embedding/emb_f16_{month}.npy"]
        grid[:, 40, 40] = grid[:, 10, 10]
        grid[:, 50, 50] = grid[:, 10, 10]
    a.arrays["embedding/valid.npy"][:, 50, 50] = 0
    result, score = similar_places(a, [lonlat(a, 10, 10)], top_k=3)
    assert result["matches"][0]["row"] == 40 and result["matches"][0]["col"] == 40
    assert result["matches"][0]["cosine_similarity"] == pytest.approx(1, abs=1e-6)
    assert np.isnan(score[50, 50])
    hits = [(h["row"], h["col"]) for h in result["matches"]]
    assert all((r-10)**2+(c-10)**2 >= 100 for r, c in hits)
    assert all((r-rr)**2+(c-cc)**2 >= 100 for i,(r,c) in enumerate(hits) for rr,cc in hits[i+1:])


@pytest.mark.parametrize("months", [["202501"], ["202512", "202512"], "202512", [], [{}], [["202512"]]])
def test_similarity_rejects_wrong_or_repeated_months(months):
    a = FakeAssets()
    with pytest.raises(DatasetError) as exc:
        similar_places(a, [lonlat(a, 10, 10)], months=months)
    assert exc.value.code == "E_XUANNV_MONTH"


def test_similarity_rejects_missing_reference_point():
    a = FakeAssets()
    a.arrays["embedding/valid.npy"][:, 10, 10] = 0
    with pytest.raises(DatasetError) as exc:
        similar_places(a, [lonlat(a, 10, 10)])
    assert exc.value.code == "E_XUANNV_POINTS"


def soil_fixture(monkeypatch):
    a = FakeAssets()
    a.arrays["aux/aoi.npy"][:] = 0
    a.arrays["aux/aoi.npy"][0, :4] = 1
    a.rasters["products/C_log_annual_10m.tif"][0, :4] = [0, .1, .8, .9]
    a.rasters["products/LS_cop30_10m.tif"][0, :4] = [1, 2, 3, 4]
    monkeypatch.setattr("gep_core.xuannv_spatial.Assets", lambda root: a)
    r = {"value": 2, "unit": "MJ·mm/(hm²·h·a)", "origin": "user", "basis": "测试情景"}
    k = {"value": 3, "unit": "t·hm²·h/(hm²·MJ·mm)", "origin": "user", "basis": "测试情景"}
    return a, r, k


def test_soil_retention_uses_product_per_pixel_not_product_of_means(monkeypatch):
    _, r, k = soil_fixture(monkeypatch)
    result = soil_retention("fixture", 2025, None, r, k, ["F"])
    assert result["result"]["value"] == pytest.approx(.228)
    assert result["result"]["value"] != pytest.approx(.33)  # incorrectly multiplying class means
    assert not result["formal"] and result["pixel_count"] == 4
    assert len(result["pixel_examples"]) == 3 and "不以示例外推" in result["pixel_examples_notice"]
    assert result["pixel_examples"][0]["soil_retention_t_per_year"] == pytest.approx(.06)


@pytest.mark.parametrize("bad", [None, {}, {"value": 2200, "unit": "MJ", "origin": "user", "basis": "错误单位"}])
def test_soil_inputs_have_no_implicit_default(monkeypatch, bad):
    _, _, k = soil_fixture(monkeypatch)
    with pytest.raises(DatasetError):
        soil_retention("fixture", 2025, None, bad, k)


@pytest.mark.parametrize("value", [-1200, 0, True, "1200", None, float("nan"), float("inf"), 10**400])
def test_wrong_soil_input_is_reported_as_user_input_not_corrupt_assets(monkeypatch, value):
    _, r, k = soil_fixture(monkeypatch)
    r["value"] = value
    with pytest.raises(DatasetError) as exc:
        soil_retention("fixture", 2025, None, r, k)
    assert exc.value.code == "E_XUANNV_INPUT"
    assert "降雨侵蚀力" in str(exc.value) and "正值" in str(exc.value)


def test_missing_soil_pixel_does_not_become_zero(monkeypatch):
    a, r, k = soil_fixture(monkeypatch)
    a.rasters["products/C_log_annual_10m.tif"][0, 0] = np.nan
    with pytest.raises(DatasetError) as e:
        soil_retention("fixture", 2025, None, r, k)
    assert e.value.code == "E_XUANNV_NODATA"
