#!/usr/local/autopkg/python
#
# ParallelsURLProvider, version 2026.11.30
# Copyright 2013 Samuel Keeley, derived from BarebonesURLProvider by Timothy Sutton
# Thanks to Michael Lynn for help with xml.dom.minidom
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import re
import xml.dom.minidom

from autopkglib import ProcessorError, URLGetter

__all__ = ["ParallelsURLProvider"]

FEED_URL = "https://update.parallels.com/desktop/v%d/parallels/parallels_updates.xml"

# Parallels Desktop 6 is the only version whose feed lives under en_us.
FEED_URL_OVERRIDES = {
    6: "https://update.parallels.com/desktop/v6/en_us/parallels/parallels_updates.xml",
}

# For plain "ParallelsDesktop", find the newest major version by checking feeds upward from LATEST_SEARCH_START until one is missing.
# Parallels went from 21 straight to 26 (there are no 22 to 25 feeds), so the search has to start at 26 or later.
LATEST_SEARCH_START = 26
LATEST_SEARCH_LIMIT = 20


class ParallelsURLProvider(URLGetter):
    description = "Provides a version, description, and DMG download for the Parallels product given."
    input_variables = {
        "product_name": {
            "required": True,
            "description": "Product to fetch URL for: ParallelsDesktop followed by a major version (for example ParallelsDesktop26), or plain ParallelsDesktop for the latest major version.",
        },
    }
    output_variables = {
        "version": {
            "description": "Version of the product.",
        },
        "url": {
            "description": "Download URL.",
        },
        "description": {"description": "Update description."},
        "parallels_major_version": {
            "description": "Major version whose update feed was used.",
        },
    }
    __doc__ = description

    def feed_url(self, major):
        return FEED_URL_OVERRIDES.get(major, FEED_URL % major)

    def get_product(self, major):
        """Return the Parallels Desktop Product element from a major version's feed, or None if there is no such feed."""
        # Some older feeds (v14, for example) come back empty when requested with --compressed, so build the curl command without it.
        curl_cmd = [self.curl_binary(), "--location", self.feed_url(major)]
        try:
            manifest_str = self.download_with_curl(curl_cmd, text=True)
            the_xml = xml.dom.minidom.parseString(manifest_str)
        except Exception:
            return None
        for a_product in the_xml.getElementsByTagName("Product"):
            if self.text_of(a_product, "ProductName") == "Parallels Desktop":
                return a_product
        return None

    @staticmethod
    def text_of(element, tag):
        nodes = element.getElementsByTagName(tag)
        if not nodes or nodes[0].firstChild is None:
            return ""
        return nodes[0].firstChild.nodeValue.strip()

    def find_latest(self):
        latest = None
        for major in range(
            LATEST_SEARCH_START, LATEST_SEARCH_START + LATEST_SEARCH_LIMIT
        ):
            product = self.get_product(major)
            if product is None:
                break
            latest = (major, product)
        if latest is None:
            raise ProcessorError(
                "Could not find a Parallels Desktop update feed for version %d or later"
                % LATEST_SEARCH_START
            )
        return latest

    def main(self):
        prod = self.env.get("product_name")
        match = re.fullmatch(r"ParallelsDesktop(\d*)", prod or "")
        if not match:
            raise ProcessorError(
                "product_name %s is invalid; it must be ParallelsDesktop or ParallelsDesktop followed by a major version, such as ParallelsDesktop26"
                % prod
            )

        if match.group(1):
            major = int(match.group(1))
            parallels = self.get_product(major)
            if parallels is None:
                raise ProcessorError(
                    "No Parallels Desktop update found in %s" % self.feed_url(major)
                )
        else:
            major, parallels = self.find_latest()
        self.output("Using the Parallels Desktop %d update feed" % major)

        version = ".".join(
            part
            for part in (
                self.text_of(parallels, tag)
                for tag in ("Major", "Minor", "SubMinor", "SubSubMinor")
            )
            if part
        )
        update = parallels.getElementsByTagName("Update")[0]
        descriptions = [
            x.firstChild.nodeValue
            for x in update.getElementsByTagName("UpdateDescription")
            if x.firstChild is not None
        ]
        en_us = [x for x in descriptions if x.startswith("en_US")]
        if en_us:
            description = "<html><body>%s</body></html>" % en_us[0].split("#", 1)[-1]
        else:
            description = descriptions[0] if descriptions else ""
        url = self.text_of(update, "FilePath")
        if not url:
            raise ProcessorError("No download URL found in %s" % self.feed_url(major))

        self.env["version"] = version
        self.env["description"] = description
        self.env["url"] = url
        self.env["parallels_major_version"] = str(major)
        self.output("Found URL %s" % self.env["url"])


if __name__ == "__main__":
    processor = ParallelsURLProvider()
    processor.execute_shell()
