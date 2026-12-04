package farm.ballydidean.weather.wear

import android.graphics.Color
import android.os.Bundle
import android.view.ViewGroup
import android.widget.FrameLayout
import androidx.activity.ComponentActivity
import androidx.core.view.WindowCompat
import androidx.core.content.ContextCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.lifecycle.lifecycleScope
import androidx.wear.protolayout.DeviceParametersBuilders
import androidx.wear.protolayout.LayoutElementBuilders.Layout
import androidx.wear.protolayout.StateBuilders
import androidx.wear.protolayout.expression.VersionBuilders.VersionInfo
import androidx.wear.protolayout.material3.materialScopeWithResources
import androidx.wear.tiles.RequestBuilders.TileRequest
import androidx.wear.tiles.renderer.TileRenderer
import farm.ballydidean.weather.wear.data.WearPreferences
import farm.ballydidean.weather.wear.data.WearRepository
import java.util.function.Consumer
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

class TilePreviewActivity : ComponentActivity() {
    private lateinit var renderer: TileRenderer

    // host the exact production tile layout without exposing a release component
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        WindowCompat.setDecorFitsSystemWindows(window, false)
        val parent = FrameLayout(this).apply {
            setBackgroundColor(Color.BLACK)
            layoutParams = ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT
            )
        }
        setContentView(parent)
        WindowInsetsControllerCompat(window, parent).apply {
            systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            hide(WindowInsetsCompat.Type.systemBars())
        }
        lifecycleScope.launch {
            val row = withContext(Dispatchers.IO) {
                val state = WearRepository(applicationContext).readState()
                val unit = WearPreferences.unit(applicationContext)
                WearPresentation.create(
                    snapshot = state.snapshot,
                    now = WearClock.now(applicationContext),
                    unit = unit,
                    evidence = state.evidence
                ).tile
            }
            renderTile(parent, row)
        }
    }

    // inflate the shared layout through the supported renderer and its collected resources
    private fun renderTile(parent: FrameLayout, row: WearForecastRow) {
        val deviceConfiguration = deviceConfiguration()
        val request = TileRequest.Builder().setDeviceConfiguration(deviceConfiguration).build()
        val root = materialScopeWithResources(
            context = this,
            protoLayoutScope = request.scope,
            deviceConfiguration = deviceConfiguration,
            allowDynamicTheme = false
        ) {
            weatherTileLayout(row, packageName)
        }
        val layout = Layout.Builder().setRoot(root).build()
        val resources = request.scope.collectResources()
        // ignore load actions because this layout uses a direct forecast launch action
        renderer = TileRenderer.Builder(
            this,
            ContextCompat.getMainExecutor(this),
            Consumer { _: StateBuilders.State -> }
        ).build()
        val rendering = renderer.inflateAsync(layout, resources, parent)
        // surface renderer failures on the activity main thread instead of hiding broken previews
        rendering.addListener({ rendering.get() }, ContextCompat.getMainExecutor(this))
    }

    // describe the real round watch display and current accessibility scale to material layout
    private fun deviceConfiguration(): DeviceParametersBuilders.DeviceParameters {
        val configuration = resources.configuration
        val previewFontScale = intent.getFloatExtra(EXTRA_FONT_SCALE, configuration.fontScale)
        return DeviceParametersBuilders.DeviceParameters.Builder()
            .setScreenWidthDp(configuration.screenWidthDp)
            .setScreenHeightDp(configuration.screenHeightDp)
            .setScreenDensity(resources.displayMetrics.density)
            .setFontScale(previewFontScale)
            .setDevicePlatform(DeviceParametersBuilders.DEVICE_PLATFORM_WEAR_OS)
            .setScreenShape(DeviceParametersBuilders.SCREEN_SHAPE_ROUND)
            .setRendererSchemaVersion(VersionInfo.Builder().setMajor(1).setMinor(300).build())
            .build()
    }

    companion object {
        internal const val EXTRA_FONT_SCALE = "farm.ballydidean.weather.wear.extra.FONT_SCALE"
    }
}
