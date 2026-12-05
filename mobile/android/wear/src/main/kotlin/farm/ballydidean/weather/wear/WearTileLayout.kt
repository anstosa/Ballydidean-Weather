package farm.ballydidean.weather.wear

import androidx.wear.protolayout.ActionBuilders.AndroidActivity
import androidx.wear.protolayout.ActionBuilders.LaunchAction
import androidx.wear.protolayout.DimensionBuilders.dp
import androidx.wear.protolayout.DimensionBuilders.expand
import androidx.wear.protolayout.LayoutElementBuilders.Column
import androidx.wear.protolayout.LayoutElementBuilders.LayoutElement
import androidx.wear.protolayout.LayoutElementBuilders.Row
import androidx.wear.protolayout.LayoutElementBuilders.CONTENT_SCALE_MODE_FIT
import androidx.wear.protolayout.ModifiersBuilders.Clickable
import androidx.wear.protolayout.layout.androidImageResource
import androidx.wear.protolayout.layout.basicImage
import androidx.wear.protolayout.layout.imageResource
import androidx.wear.protolayout.material3.MaterialScope
import androidx.wear.protolayout.material3.Typography
import androidx.wear.protolayout.material3.primaryLayout
import androidx.wear.protolayout.material3.text
import androidx.wear.protolayout.material3.textEdgeButton
import androidx.wear.protolayout.types.layoutString

// build the production tile surface for both the service and renderer-backed previews
internal fun MaterialScope.weatherTileLayout(row: WearForecastRow, targetPackage: String): LayoutElement {
    // retain whole condition words beside enlarged artwork on compact watches
    val conditionTypography = if (deviceConfiguration.screenWidthDp < 224) Typography.BODY_SMALL else Typography.LABEL_SMALL
    val forecast = Clickable.Builder().setId("forecast").setOnClick(
        LaunchAction.Builder().setAndroidActivity(
            AndroidActivity.Builder()
                .setPackageName(targetPackage)
                .setClassName(ForecastActivity::class.java.name)
                .build()
        ).build()
    ).build()
    return primaryLayout(
        titleSlot = { text(row.time.layoutString, typography = Typography.LABEL_SMALL) },
        // reserve compact tile height by keeping conditions beside the artwork
        mainSlot = {
            Row.Builder().setWidth(expand()).addContent(
                protoLayoutScope.basicImage(
                    resource = imageResource(androidImage = androidImageResource(row.artwork)),
                    width = dp(96f),
                    height = dp(96f),
                    contentScaleMode = CONTENT_SCALE_MODE_FIT
                )
            ).addContent(
                Column.Builder().setWidth(expand())
                    .addContent(text(row.temperature.layoutString, typography = Typography.TITLE_LARGE))
                    .addContent(text(row.description.layoutString, typography = conditionTypography, maxLines = 3))
                    .build()
            ).build()
        },
        bottomSlot = { textEdgeButton(onClick = forecast) { text("Forecast".layoutString) } }
    )
}
