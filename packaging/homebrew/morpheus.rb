# Homebrew cask template, filled at release: the Release workflow sets `version`
# and `sha256` (the SHA-256 of Morpheus-macOS.dmg as listed in SHA256SUMS) and
# attaches the filled morpheus.rb to the release. The zero placeholder below
# never matches a real download, so an unfilled cask fails closed.
cask "morpheus" do
  version "0.0.0"
  sha256 "0000000000000000000000000000000000000000000000000000000000000000"

  url "https://github.com/equinox436/MORPHEUS/releases/download/v#{version}/Morpheus-macOS.dmg",
      verified: "github.com/equinox436/MORPHEUS/"
  name "Morpheus"
  desc "Open-source voice and screen agent that clicks and types in your apps"
  homepage "https://equinox436.github.io/MORPHEUS/"

  livecheck do
    url :url
    strategy :github_latest
  end

  depends_on arch: :arm64
  depends_on macos: ">= :sonoma"

  app "Morpheus.app"

  zap trash: [
    "~/.config/morpheus",
    "~/.morpheus",
    "~/Library/Application Support/Morpheus",
    "~/Library/Logs/Morpheus",
    "~/Library/Preferences/ai.morpheus.app.plist",
  ]

  caveats <<~EOS
    Morpheus is not notarized yet. The first time you open it, macOS blocks it:
    open System Settings > Privacy & Security and click Open Anyway.
  EOS
end
